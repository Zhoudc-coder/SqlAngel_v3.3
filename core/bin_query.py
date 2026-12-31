# -*- coding: utf-8 -*-
"""按项目识别支架和中支撑码，批量解析最新绑定并读取分Bin字段。
映射里的 D、7、M 是历史角色标识，分别代表支架、CS 和滑块，不作为实际尾码。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Callable

from .storage import RowStore
from db.connection import DbClient, read_latest_rows

from .binding import Binding, check_unbind, recheck, resolve_master
from .convert import make_row_formatter
from .query_stats import BatchTimings
from .registry import Registry

ProgressFn = Callable[[int, int, str], None]

BIN_BATCH_SIZE = 10_000


def detect_code_type(code: str) -> str | None:
    """返回 'D' / '7' / 'M' / None（无法识别）。"""
    c = (code or "").strip()
    if len(c) != 9 or any(ch.isspace() for ch in c):
        return None
    last = c[-1].upper()
    if last in ("D", "7", "M"):
        return last
    return None


@dataclass(slots=True)
class _BinRow(Binding):
    values: list[Any] = field(default_factory=list)
    m_codes: dict[str, str] = field(default_factory=dict)

    def step_key(self, step: dict) -> str:
        if step["key_type"] == "D":
            return self.bracket
        if step["key_type"] == "7":
            return self.downstream("cs")
        return self.m_codes.get(step.get("key_source", ""), "")


def run_bin_query(
    client: DbClient,
    registry: Registry,
    codes: list[str],
    include_query_code: bool = True,
    date_epoch: str = "1900-01-01",
    progress: ProgressFn | None = None,
    *,
    key_only: bool = False,
) -> dict:
    """分批递进查表，逐批释放数据库原始记录，并保持输入顺序及输出列布局。"""
    plan = registry.bin_steps(key_only)
    trace = RowStore(7)
    steps = []
    for step in plan:
        fields = [o["db"] for o in step["outputs"]]
        # 关键模式的时间只作取最新及追溯使用，不能加入预览/导出列。
        requested = [*fields, "TestTime"] if key_only else fields
        steps.append((step, list(dict.fromkeys(requested)), make_row_formatter(fields, date_epoch)))
    if not steps or steps[0][0]["table"] != registry.links["master"] or steps[0][0]["sn_field"] != "SN":
        raise ValueError("分Bin映射首步必须由 Bracket 绑码记录提供")
    headers = registry.bin_headers(include_query_code, key_only)
    rows = RowStore(len(headers))
    errors: list[dict] = []
    timings = BatchTimings()
    processing_seconds = 0.0
    total = len(codes)
    last_report = 0.0

    for start in range(0, total, BIN_BATCH_SIZE):
        raw_batch = codes[start : start + BIN_BATCH_SIZE]
        end = start + len(raw_batch)
        batch_started = perf_counter()
        if getattr(client, "stream_queries", False) is True:
            client.input_span = (start + 1, end)
        db_seconds = 0.0
        rows_read = 0
        slow_step = ""
        slow_seconds = 0.0

        def read(table: str, db_field: str, keys, columns: list[str]) -> tuple[dict, dict]:
            nonlocal db_seconds, rows_read, slow_step, slow_seconds, last_report
            now = perf_counter()
            if progress and now - last_report >= 0.5:
                progress(start, total, f"查询 {table} · 本批第 {start + 1:,}–{end:,} 条")
                last_report = now
            lookup_started = perf_counter()
            hits, failures = read_latest_rows(client, table, db_field, keys, columns)
            seconds = perf_counter() - lookup_started
            db_seconds += seconds
            rows_read += len(hits)
            if seconds > slow_seconds:
                slow_seconds = seconds
                slow_step = f"最耗时步骤 {table}.{db_field} {seconds:.3f} 秒"
            return hits, failures

        batch = []
        for raw in raw_batch:
            code = raw.strip()
            item = _BinRow(code, values=[code] if include_query_code else [])
            kind = registry.codes.detect(code)
            if kind == "Bracket_SN":
                item.bracket = code
            elif kind == "CS_SN":
                item.cs = code
            else:
                item.fail("分Bin只接受当前项目定义的 Bracket_SN 或 CS_SN", "格式异常")
            batch.append(item)

        resolve_master(batch, read, steps[0][1], links=registry.links, rules=registry.guard_codes)
        check_unbind(client, batch, read, registry.links)
        for item in batch:
            if not item.error:
                initial = steps[0][2](item.master)
                item.values.extend(initial)
                if key_only:
                    for out, v in zip(plan[0]["outputs"], initial):
                        if v is None or v == "":
                            item.missing.append("主表最新记录为空 " + out["name"])

        m_cache = {}
        for step, fields, format_row in steps[1:]:
            table = step["table"]
            outputs = step["outputs"]
            keys = [(item, item.step_key(step)) for item in batch if not item.error]
            required = {key: None for _, key in keys if key}
            hits, failures = ({}, {})
            if step["key_type"] == "M":
                # 合并左右位置的查找键，回填时仍逐位置使用原始映射。
                if table not in m_cache:
                    both = dict.fromkeys(v for x in batch if not x.error for v in x.m_codes.values() if v)
                    union = list(
                        dict.fromkeys(f for st, fs, _ in steps if st["table"] == table for f in fs)
                    )
                    m_cache[table] = read(table, step["sn_field"], both, union) if both else ({}, {})
                hits, failures = m_cache[table]
            elif required:
                hits, failures = read(table, step["sn_field"], required, fields)
            for item, key in keys:
                if key in failures:
                    item.fail(failures[key])
                    continue
                row = hits.get(key)
                if row is None:
                    if item.cs_blocked and step["key_type"] in ("7", "M"):
                        item.values.extend([""] * len(outputs))
                        continue
                    item.missing.append("缺少 " + table + " " + step.get("key_source", ""))
                    item.values.extend([""] * len(outputs))
                    continue
                item.note(table + step.get("key_source", ""), row)
                values = format_row(row)
                item.values.extend(values)
                if key_only:
                    empty = [out["name"] for out, v in zip(outputs, values) if v is None or v == ""]
                    if empty:
                        item.missing.append(table + " 最新记录为空的字段 " + "、".join(empty))
                        if registry.provisional and table == "Table_CS模组绑码":
                            item.notes.append(
                                "外侧厚度暂按 12 月列名读取，未用其他位置补值，请用完整分Bin核对两组原列"
                            )
                if not key_only and step["key_type"] == "7":
                    for output, value in zip(outputs, values):
                        if output["name"] in ("SNB", "SNC"):
                            code = str(value or "")
                            if (
                                code
                                and registry.guard_codes
                                and registry.codes.detect(code) != "Slider_SN"
                            ):
                                item.missing.append(
                                    output["name"] + " 不符合滑块码规则，已停止该位置的 CA 关联"
                                )
                            else:
                                item.m_codes[output["name"]] = code

        pending = [x for x in batch if not x.error]
        recheck(client, pending, read, registry.links)
        for x in pending:
            if x.error:
                x.values = [x.code] if include_query_code else []
        for item in batch:
            trace.append(item.record(len(rows) + 1))
            if item.error:
                if item.state == "关联冲突":
                    item.values = [item.code] if include_query_code else []
                errors.append({"code": item.code, "error": item.error})
                item.values.extend([""] * (len(headers) - len(item.values)))
            if key_only and registry.order is not None:
                offset = int(include_query_code)
                item.values = item.values[:offset] + [item.values[offset + i] for i in registry.order]
            rows.append(item.values)

        timings.add(len(batch), rows_read, db_seconds, slow_step)
        processing_seconds += perf_counter() - batch_started - db_seconds
        if progress:
            progress(end, total, "已完成分Bin查询")
            last_report = perf_counter()

    return {
        "key_only": key_only,
        "trace": trace.finish(),
        "headers": headers,
        "rows": rows.finish(),
        "errors": errors,
        "diagnostics": [timings.summary("分Bin输入批次", processing_seconds)],
    }
