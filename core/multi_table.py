# -*- coding: utf-8 -*-
"""多表查找：把用户输入的码作为查找键，在勾选的多张表中按主键“SN”批量查询。

说明：
  - 统一匹配每张表的主键字段“SN”。
  - 每张表的结果：首列是输入码（标题为“SN”），后面跟该表要导出的字段，
    且行顺序与输入码顺序一致；查不到的码输出一行空值，便于定位未命中的码。
  - “有重复数据时只保留最新一条”按 TestTime 最新一条处理。
"""

from __future__ import annotations

from time import monotonic, perf_counter
from typing import Callable

from db.connection import DbClient
from .matches import assemble

from .registry import Registry

ProgressFn = Callable[[int, int, str], None]

BATCH_SIZE = 1000
PROGRESS_INTERVAL = 0.5
MATCH_FIELD = "SN"


def _fetch_match_batches(
    client: DbClient, table: str, codes: list[str], fields: list[str], latest=False
):
    batch_lookup = getattr(client, "iter_code_match_batches", None)
    if batch_lookup is not None:
        opts = (
            {"keep_latest": latest, "group_all": True}
            if getattr(client, "stream_queries", False) is True
            else {}
        )
        yield from batch_lookup(table, MATCH_FIELD, codes, fields, BATCH_SIZE, **opts)
        return
    for start in range(0, len(codes), BATCH_SIZE):
        batch = codes[start : start + BATCH_SIZE]
        started = perf_counter()
        rows = client.fetch_by_field_in(table, MATCH_FIELD, batch, fields)
        yield batch, rows, "参数批查", perf_counter() - started
        del rows


def run_multi_table_query(
    client: DbClient,
    registry: Registry,
    table_names: list[str],
    codes: list[str],
    include_all: bool = False,
    keep_latest: bool = False,
    progress: ProgressFn | None = None,
    date_epoch: str = "1900-01-01",
) -> dict:
    """执行多表查找。

    date_epoch：日期字段（TestTime/StartTime/EndTime）格式化用的基准日。
    progress：查询阶段统计当前表已查的不同 SN 数，整理阶段统计已处理的原始输入条数。

    返回：
      {
        "tables": [{"name", "headers", "rows"}, ...],
        "codes": [...],
        "match_field": "SN",
        "queried_count": int,       # 按表累计实际查询的不同 SN 数
        "diagnostics": [...],
      }
    """
    match_field = MATCH_FIELD

    # 只去掉 SQL 参数中的重复码，输出仍按原始输入顺序逐条展开。
    normalized_codes = [(raw or "").strip() for raw in codes]
    lookup_codes = list(dict.fromkeys(c for c in normalized_codes if c))
    lookup_total = len(lookup_codes)
    input_total = len(codes)
    tables_out: list[dict] = []
    diagnostics: list[str] = []
    total_tables = len(table_names)
    last_report = 0.0

    def report(current: int, total: int, message: str, *, force: bool = False) -> None:
        nonlocal last_report
        if progress is None:
            return
        now = monotonic()
        if force or now - last_report >= PROGRESS_INTERVAL:
            last_report = now
            progress(current, total, message)

    for ti, table_name in enumerate(table_names):
        table_label = f"第 {ti + 1}/{total_tables} 张表 {table_name}"
        table = registry.get_table(table_name)
        if table is None:
            raise ValueError(f"{table_label} 未注册，无法确认本次查询完整性")

        querying = f"{table_label} · 已查不同 SN"
        report(0, lookup_total, querying, force=True)

        # 输出字段：有用字段或全部字段（均不含 TestData/JsonData）
        base_fields = registry.useful_fields(table, include_all)
        # 匹配字段放最前，避免重复
        output_fields = [match_field] + [f for f in base_fields if f != match_field]

        load_fields = list(output_fields)
        if keep_latest:
            load_fields.append("TestTime")
        load_fields = list(dict.fromkeys(load_fields))

        def on_batch(done, total, mode):
            report(done, total, querying + " · " + mode, force=done == total)

        missing = (
            client.missing_fields(table_name, load_fields, match_field)
            if getattr(client, "stream_queries", False) is True
            else []
        )
        batches = _fetch_match_batches(client, table_name, lookup_codes, load_fields, keep_latest)
        rows, trace, _, timings, processing_seconds = assemble(
            normalized_codes,
            lookup_codes,
            batches,
            match_field,
            output_fields[1:],
            keep_latest,
            date_epoch,
            on_batch,
            missing=missing,
        )
        tables_out.append(
            {
                "name": table_name,
                "headers": output_fields,
                "rows": rows,
                "trace": trace,
                "missing": missing,
            }
        )
        diagnostics.append(timings.summary(table_label, processing_seconds))
        report(input_total, input_total, f"{table_label} · 输出 {len(rows):,} 行", force=True)

    return {
        "tables": tables_out,
        "codes": codes,
        "match_field": match_field,
        "queried_count": lookup_total * len(tables_out),
        "diagnostics": diagnostics,
    }
