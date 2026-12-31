# -*- coding: utf-8 -*-
"""时间范围查询：按 TestTime 区间一次查询多张表。"""

from __future__ import annotations

from typing import Any, Callable

from db.connection import DbClient, DbError

from .convert import DATETIME_FIELDS, format_cell
from .storage import RowStore
from .registry import Registry

ProgressFn = Callable[[int, int, str], None]
TableDoneFn = Callable[[dict], None]


def drop_empty_columns(headers: list[str], rows: list[list]):
    """剔除整列全为空（None/空串）的字段，返回 (headers, rows, dropped)。"""
    if not rows:
        return headers, rows, []
    keep = []
    dropped = []
    for i, h in enumerate(headers):
        if any(r[i] not in (None, "") for r in rows):
            keep.append(i)
        else:
            dropped.append(h)
    new_headers = [headers[i] for i in keep]
    new_rows = [[r[i] for i in keep] for r in rows]
    return new_headers, new_rows, dropped


def run_time_query(
    client: DbClient,
    registry: Registry,
    table_names: list[str],
    start,
    end,
    sn_filter: str | None,
    include_all: bool = False,
    max_rows: int = 0,
    date_epoch: str = "1900-01-01",
    progress: ProgressFn | None = None,
    on_table_done: TableDoneFn | None = None,
) -> dict:
    """执行时间范围查询。

    start/end 为 Python datetime，直接作为 datetime 参数与库内 TestTime(datetime) 比较，
    无隐式类型转换，边界精确。

    progress 约定（按“表”推进，便于界面显示 已完成/总表数）：
      progress(已完成表数, 总表数, msg)。

    on_table_done：每张表查询完成后立即回调（用于“查完一张立即存盘”，中断也不丢数据）。

    返回：
      {
        "tables": [ {"name", "headers", "rows", "truncated", "dropped"} , ... ],
        "errors": [ {"table", "error"}, ... ]
      }
    """
    results: list[dict[str, Any]] = []
    errors: list[dict] = []
    total = len(table_names)

    for idx, name in enumerate(table_names):
        if progress:
            progress(idx, total, f"正在查询 {name}")
        table = registry.get_table(name)
        item: dict | None = None
        try:
            if table is None:
                raise DbError("未知表名")
            fields = registry.useful_fields(table, include_all)

            def on_rows(n: int) -> None:
                if progress:
                    progress(idx, total, f"正在查询 {name}（已读取 {n} 行）")

            stream = getattr(client, "stream_queries", False) is True
            missing = client.missing_fields(name, fields) if stream else []
            limit = max_rows + 1 if max_rows > 0 else 0
            opts = {"stream": True} if stream else {}
            batches = client.fetch_by_time(
                name, fields, start, end, sn_filter, limit, on_rows=on_rows, **opts
            )
            if not stream:
                batches = ([[r.get(f, "") for f in fields] for r in batches],)
            dates = [(i, f) for i, f in enumerate(fields) if f in DATETIME_FIELDS]
            empty = (
                set()
                if include_all
                else {i for i, f in enumerate(fields) if f != "SN" and f not in missing}
            )
            sn = fields.index("SN") if "SN" in fields else None
            blank = 0
            store = RowStore(len(fields))
            truncated = False
            for batch in batches:
                for raw in batch:
                    if limit and len(store) >= max_rows:
                        truncated = True
                        break
                    values = list(raw)
                    if len(values) != len(fields):
                        raise DbError("时间查询返回列数异常")
                    if sn is not None and values[sn] in ("", None):
                        blank += 1
                    for i, f in dates:
                        values[i] = format_cell(f, values[i], date_epoch)
                    if empty:
                        empty = {i for i in empty if values[i] is None or values[i] == ""}
                    store.append(values)
            if not store:
                empty.clear()
            keep = [i for i in range(len(fields)) if i not in empty]
            headers = [fields[i] for i in keep]
            dropped = [fields[i] for i in sorted(empty)]
            rows = store.finish(keep if empty else None)
            item = {
                "name": name,
                "headers": headers,
                "rows": rows,
                "truncated": truncated,
                "dropped": dropped,
                "missing": missing,
                "blank_sn": blank,
            }
            results.append(item)
            if progress:
                progress(idx + 1, total, f"{name} 完成，共 {len(rows)} 行")
        except DbError as exc:
            errors.append({"table": name, "error": str(exc)})
            if progress:
                progress(idx + 1, total, f"{name} 查询失败")

        # 查完一张立即存盘（回调失败不中断整体查询，仅记录错误）
        if item is not None and on_table_done is not None:
            try:
                on_table_done(item)
            except Exception as exc:  # noqa: BLE001
                item["saved"] = False
                errors.append({"table": name, "error": f"保存失败：{exc}"})
            else:
                item["saved"] = True

    return {
        "tables": results,
        "errors": errors,
        "requested": list(table_names),
        "begin": start,
        "exclusive": end,
        "filter": sn_filter,
        "partial": bool(errors or any(t["truncated"] or t["missing"] for t in results)),
    }


def time_bounds(start, end, include_last_second):
    """界面显示整秒。相邻批次选不含终点，日常查询可包含整个结束秒。"""
    from datetime import timedelta

    start = start.replace(microsecond=0)
    end = end.replace(microsecond=0)
    if include_last_second:
        end += timedelta(seconds=1)
    if start >= end:
        raise ValueError("查询时间范围为空，请检查起止时间和结束秒设置。")
    return start, end
