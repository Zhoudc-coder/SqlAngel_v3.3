# -*- coding: utf-8 -*-
"""后台线程：把耗时的数据库查询放到 QThread，避免卡住界面。"""

from __future__ import annotations

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from time import perf_counter

from PySide6.QtCore import QThread, Signal

from core import exporter
from core.bin_query import run_bin_query
from core.custom_query import run_custom_query
from core.delivery import check_counts, export_jobs, time_manifest, write_metrics
from core.multi_code import run_multi_code
from core.multi_table import run_multi_table_query
from core.time_query import run_time_query
from db.connection import CancelledError, DbClient, check_cancelled

ExportSheets = list[tuple[str, list[str], list[list]]]


class Worker(QThread):
    """通用后台任务线程。

    fn 需接受关键字参数 progress(current, total, message)。
    """

    progress = Signal(int, int, str)
    finished_ok = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:  # noqa: D401
        try:
            kwargs = dict(self._kwargs)
            kwargs.setdefault("progress", self._emit_progress)
            result = self._fn(*self._args, **kwargs)
            if hasattr(self, "source"):
                result["module"] = self.module
                result["project"] = getattr(self, "project", "")
                check_counts(result, self.source)
            if hasattr(self, "metrics_folder"):
                write_metrics(self.metrics_folder, self.module, result)
            self.finished_ok.emit(result)
        except CancelledError as exc:
            self._failure_log(exc)
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc) + self._failure_log(exc))

    def _failure_log(self, exc):
        result = {"metrics": getattr(exc, "metrics", None)}
        if result["metrics"] and hasattr(self, "metrics_folder"):
            write_metrics(self.metrics_folder, self.module, result)
            return "\n" + result["metric_note"]
        return ""

    def _emit_progress(self, cur: int, total: int, msg: str) -> None:
        self.progress.emit(cur, total, msg)


def make_bin_task(
    conn_cfg: dict,
    query_timeout: int,
    registry,
    codes: list[str],
    include_query_code: bool,
    date_epoch: str,
    key_only: bool = False,
):
    def task(progress=None):
        started = perf_counter()
        client = DbClient(conn_cfg, query_timeout)
        client.connect()
        try:
            result = run_bin_query(
                client,
                registry,
                codes,
                include_query_code,
                date_epoch=date_epoch,
                progress=progress,
                key_only=key_only,
            )
            result["metrics"] = getattr(client, "metrics", [])
            result["elapsed_seconds"] = perf_counter() - started
            return result
        finally:
            client.close()

    return task


def make_time_task(
    conn_cfg: dict,
    query_timeout: int,
    registry,
    table_names: list[str],
    start,
    end,
    sn_filter: str | None,
    include_all: bool,
    max_rows: int,
    date_epoch: str,
    save_dir: str | None = None,
    save_format: str = "xlsx",
    project: str = "",
):
    def task(progress=None):
        started = perf_counter()
        save_elapsed = 0.0
        client = DbClient(conn_cfg, query_timeout)
        client.connect()
        try:
            on_done = None
            if save_dir:
                folder = Path(save_dir)
                folder.mkdir(parents=True, exist_ok=False)
                marker = folder / "任务未完成.txt"
                marker.write_text("未生成最终清单，请勿合并使用", encoding="utf-8")
                names = {}

                def _save_one(item: dict) -> None:
                    nonlocal save_elapsed
                    save_started = perf_counter()
                    try:
                        p = Path(save_dir)
                        p.mkdir(parents=True, exist_ok=True)
                        fn = exporter.safe_filename(item["name"])
                        names[item["name"]] = fn + "." + save_format
                        if save_format == "csv":
                            exporter.save_csv(p / f"{fn}.csv", item["headers"], item["rows"])
                        else:
                            exporter.save_xlsx(
                                p / f"{fn}.xlsx", [(item["name"], item["headers"], item["rows"])]
                            )
                    finally:
                        save_elapsed += perf_counter() - save_started

                on_done = _save_one

            result = run_time_query(
                client,
                registry,
                table_names,
                start,
                end,
                sn_filter,
                include_all,
                max_rows,
                date_epoch=date_epoch,
                progress=progress,
                on_table_done=on_done,
            )
            result["metrics"] = getattr(client, "metrics", [])
            result["project"] = project
            result["elapsed_seconds"] = perf_counter() - started - save_elapsed
            if save_dir:
                try:
                    time_manifest(folder / "批次核对.csv", result, names, True)
                    if result["partial"]:
                        marker.write_text("部分完成，详见批次核对.csv", encoding="utf-8")
                    else:
                        marker.unlink()
                except Exception as exc:
                    result["partial"] = True
                    result["errors"].append({"table": "批次核对", "error": str(exc)})
            return result
        finally:
            client.close()

    return task


def make_test_task(conn_cfg: dict):
    def task(progress=None):
        client = DbClient(conn_cfg, 30)
        return client.test()

    return task


def make_multi_code_task(
    conn_cfg: dict,
    query_timeout: int,
    codes: list[str],
    selected_categories: list[str],
    forced_type: str | None,
    include_input_code: bool = True,
    registry=None,
):
    def task(progress=None):
        started = perf_counter()
        client = DbClient(conn_cfg, query_timeout)
        client.connect()
        try:
            result = run_multi_code(
                client,
                codes,
                selected_categories,
                forced_type=forced_type,
                registry=registry,
                include_input_code=include_input_code,
                progress=progress,
            )
            result["metrics"] = getattr(client, "metrics", [])
            result["elapsed_seconds"] = perf_counter() - started
            return result
        finally:
            client.close()

    return task


def make_custom_query_task(
    conn_cfg: dict,
    query_timeout: int,
    table: str,
    lookup_field: str,
    output_fields: list[str],
    codes: list[str],
    keep_latest: bool,
    cancel_event=None,
    date_epoch: str = "1900-01-01",
):
    def task(progress=None):
        check_cancelled(cancel_event)
        started = perf_counter()
        client = DbClient(conn_cfg, query_timeout)
        client.connect()
        try:
            result = run_custom_query(
                client,
                table,
                lookup_field,
                output_fields,
                codes,
                keep_latest,
                progress=progress,
                cancel_event=cancel_event,
                date_epoch=date_epoch,
            )
            result["metrics"] = getattr(client, "metrics", [])
            result["elapsed_seconds"] = perf_counter() - started
            result["input_count"] = len(codes)
            return result
        finally:
            client.close()

    return task


def make_export_task(jobs, fmt, result):
    return lambda progress=None: export_jobs(jobs, fmt, result, progress)


def make_schema_task(conn, timeout, registry, out):
    def task(progress=None):
        client = DbClient(conn, timeout)
        try:
            data = client.inspect_schema(registry)
            exporter.save_csv(out, ["dbo 数据表", "核对结果", "字段或类型"], data)
            return (out, data)
        finally:
            client.close()

    return task


def make_multi_table_task(
    conn_cfg: dict,
    query_timeout: int,
    registry,
    table_names: list[str],
    codes: list[str],
    include_all: bool,
    keep_latest: bool,
    date_epoch: str = "1900-01-01",
    parallel=1,
):
    def task(progress=None):
        started = perf_counter()
        lanes = min(max(1, int(parallel)), 3, len(table_names))
        if lanes > 1:
            # 每个任务独占连接，不共享 ODBC 游标。按勾选顺序汇总，任一错误直接上抛。
            parts = [None] * len(table_names)

            def one(name):
                return make_multi_table_task(
                    conn_cfg,
                    query_timeout,
                    registry,
                    [name],
                    codes,
                    include_all,
                    keep_latest,
                    date_epoch,
                )()

            with ThreadPoolExecutor(max_workers=lanes) as pool:
                tasks = {pool.submit(one, name): i for i, name in enumerate(table_names)}
                try:
                    for done, future in enumerate(as_completed(tasks), 1):
                        pos = tasks[future]
                        parts[pos] = future.result()
                        if progress:
                            progress(done, len(parts), f"{lanes} 路并行 · 已完成 {table_names[pos]}")
                except Exception:
                    for future in tasks:
                        future.cancel()
                    raise
            return {
                "tables": [r["tables"][0] for r in parts],
                "codes": codes,
                "match_field": "SN",
                "queried_count": sum(r["queried_count"] for r in parts),
                "metrics": [m for r in parts for m in r["metrics"]],
                "diagnostics": [d for r in parts for d in r["diagnostics"]],
                "elapsed_seconds": perf_counter() - started,
            }
        client = DbClient(conn_cfg, query_timeout)
        client.connect()
        try:
            result = run_multi_table_query(
                client,
                registry,
                table_names,
                codes,
                include_all,
                keep_latest,
                progress=progress,
                date_epoch=date_epoch,
            )
            result["metrics"] = getattr(client, "metrics", [])
            result["elapsed_seconds"] = perf_counter() - started
            return result
        finally:
            client.close()

    return task
