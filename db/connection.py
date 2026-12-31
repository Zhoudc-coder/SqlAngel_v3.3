# -*- coding: utf-8 -*-
"""SQL Server 连接层（基于 pyodbc，懒加载）。

pyodbc 在 import 本模块时不做顶层导入，而是在真正连接时导入，
这样即使机器上没装 pyodbc，程序也能启动并在连接时报出友好错误。
"""

from __future__ import annotations

import re
from threading import Lock
from collections.abc import Iterable
from time import perf_counter
from typing import Any

from .groups import MatchGroups
from . import readonly
from .readonly import DbError, _latest_code_query, target_name, quote_ident as quote_ident
from .selection import Conflict, select_latest

CODE_LOOKUP_BATCH_SIZE = 800
CODE_LOOKUP_SCAN_BATCH_SIZE = 50_000
MULTI_TABLE_SCAN_BATCH_SIZE = 25_000


class CancelledError(DbError):
    """用户主动取消查询（区别于真正的数据库错误）。"""


def check_cancelled(cancel_event: Any = None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("查询已取消")


def _key_collation(info: dict) -> str:
    name = info.get("collation_name") or ""
    return name if re.fullmatch(r"[A-Za-z0-9_]+", name) else ""


def read_latest_rows(
    client: DbClient, table: str, field: str, keys: Iterable[str], fields: list[str]
) -> tuple[dict[str, dict], dict[str, str]]:
    """统一批量查询接口，兼容只提供单码点查的客户端。"""
    batch_lookup = getattr(client, "fetch_latest_code_rows", None)
    if batch_lookup is not None:
        return batch_lookup(table, field, keys, fields)

    rows, errors = {}, {}
    for key in dict.fromkeys(keys):
        try:
            row = client.fetch_latest_by_sn(table, field, key, fields)
        except DbError as exc:
            errors[key] = str(exc)
        else:
            if row:
                rows[key] = row
    return rows, errors


VARIANTS = {
    "Table_成品AOI检测": {"Base_Mid"},
    "Table_中框良率": {"Left_HsgSN", "Right_HsgSN"},
}


def _odbc_value(value):
    text = str(value or "")
    if "\x00" in text:
        raise DbError("连接参数含无效字符")
    if ";" in text or "{" in text or "}" in text or text != text.strip():
        return "{" + text.replace("}", "}}") + "}"
    return text


def build_connection_string(conn: dict, mask_password: bool = False) -> str:
    parts = []
    driver = (conn.get("driver") or "").strip()
    if any(c in driver for c in "{};\x00") or any(
        ch in str(conn.get(k, "")) for k in ("server", "database", "port") for ch in ("{", "}", ";", "\0")
    ):
        raise DbError("请检查驱动、服务器、端口与数据库名，不允许附加连接参数")
    if driver:
        parts.append(f"DRIVER={{{driver}}}")
    server = (conn.get("server") or "").strip()
    port = conn.get("port")
    if server:
        if port:
            parts.append(f"SERVER={server},{port}")
        else:
            parts.append(f"SERVER={server}")
    database = (conn.get("database") or "").strip()
    if database:
        parts.append(f"DATABASE={database}")
    if conn.get("trusted_connection"):
        parts.append("Trusted_Connection=yes")
    else:
        parts.append(f"UID={_odbc_value(conn.get('username'))}")
        pwd = conn.get("password", "") or ""
        parts.append(f"PWD={'***' if (mask_password and pwd) else _odbc_value(pwd)}")
    # 旧版 "SQL Server" 驱动不支持 Encrypt / TrustServerCertificate 关键字，需跳过，
    # 否则会报 “无效的连接字符串属性”。
    legacy_driver = driver.strip().lower() == "sql server"
    if not legacy_driver:
        if conn.get("trust_server_certificate"):
            parts.append("TrustServerCertificate=yes")
        parts.append(f"Encrypt={'yes' if conn.get('encrypt') else 'no'}")
    return ";".join(parts)


def list_odbc_drivers() -> list[str]:
    """返回本机已安装的 ODBC 驱动名列表（供设置对话框检测）。"""
    pyodbc = _import_pyodbc()
    try:
        return [d for d in pyodbc.drivers() if d]
    except Exception:  # noqa: BLE001
        return []


def _import_pyodbc():
    try:
        import pyodbc  # noqa: PLC0415 - 懒加载
    except ImportError as exc:
        raise DbError(
            "未安装 pyodbc，无法连接数据库。\n"
            "请执行：pip install pyodbc\n"
            "并确认服务器已安装“ODBC Driver 17/18 for SQL Server”。"
        ) from exc
    # 首次创建 ODBC 环境之前禁用池，关闭客户端后不保留上一项目的会话。
    pyodbc.pooling = False
    return pyodbc


class _TargetGate:
    """同一进程仅允许一个目标。覆盖连接建立期间和同库并行任务。"""

    def __init__(self):
        self.lock = Lock()
        self.target = None
        self.count = 0

    def acquire(self, cfg):
        target = tuple(str(cfg.get(k, "")).strip() for k in ("server", "port", "database"))
        with self.lock:
            if self.count and self.target != target:
                raise DbError("上一数据库的连接尚未关闭，已阻止访问其他数据库。")
            self.target = target
            self.count += 1

    def release(self):
        with self.lock:
            self.count -= 1
            if not self.count:
                self.target = None


_gate = _TargetGate()


class DbClient:
    """轻量 SQL Server 客户端，返回 dict 形式的行。"""

    verify_relationships = True
    stream_queries = True

    def __init__(self, conn_cfg: dict, query_timeout: int = 600):
        self._conn_cfg = dict(conn_cfg)
        self._reserved = False
        self._query_timeout = max(0, int(query_timeout))
        self._conn = None
        self._pyodbc = None
        self.metrics = []
        self.input_span = ("", "")
        self._visible = {}
        self._timer = None
        self._code_key_info: dict[tuple[str, str], dict] = {}

    def connect(self) -> None:
        if self._conn is not None:
            return
        pyodbc = _import_pyodbc()
        conn_str = build_connection_string(self._conn_cfg)
        timeout = int(self._conn_cfg.get("connect_timeout", 15) or 15)
        _gate.acquire(self._conn_cfg)
        self._reserved = True
        try:
            self._conn = pyodbc.connect(conn_str, timeout=timeout, readonly=True, autocommit=False)
            self._conn.timeout = self._query_timeout
        except Exception as exc:  # noqa: BLE001 - 需给用户友好中文提示
            self.close()
            masked = build_connection_string(self._conn_cfg, mask_password=True)
            raise DbError(f"连接失败：{exc}\n连接串（密码已隐藏）：{masked}") from exc
        self._pyodbc = pyodbc

    def close(self) -> None:
        self._visible.clear()
        self._code_key_info.clear()
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception as exc:
                # 无法确认旧库已释放时保留占用，禁止再连接另一数据库。
                raise DbError("连接关闭失败，请退出程序后重试。") from exc
            self._conn = None
        if self._reserved:
            _gate.release()
            self._reserved = False

    @property
    def _connection(self):
        if self._conn is None:
            self.connect()
        return self._conn

    def test(self) -> tuple[bool, str]:
        """测试连接，返回 (是否成功, 提示信息)。"""
        try:
            self.connect()
            self.execute(readonly.PROBE)
            return True, "连接成功"
        except DbError as exc:
            return False, str(exc)
        finally:
            self.close()

    def execute(
        self,
        sql: readonly._Select,
        params: list | tuple | None = None,
        on_rows: Any = None,
        cancel_event: Any = None,
        *,
        groups=None,
    ) -> list[dict[str, Any]] | MatchGroups:
        rows = []
        for cols, batch in self._read(sql, params, on_rows, cancel_event):
            if groups is not None:
                groups.add(cols, batch)
            else:
                rows.extend(dict(zip(cols, raw, strict=True)) for raw in batch)
        return groups if groups is not None else rows

    def missing_fields(self, table, fields, lookup=None):
        optional = VARIANTS.get(table, set()).intersection(fields)
        if not optional:
            return []
        if table not in self._visible:
            # 只对有版本差异的表读取列目录，每个连接只读一次。
            try:
                rows = self.execute(readonly.VISIBLE, [target_name(table)])
            except DbError:
                rows = []
            self._visible[table] = {r["name"] for r in rows}
        visible = self._visible[table]
        if not visible or not {"SN", "TestTime"} <= visible:
            return []  # 正常查询原列，失败时沿用查询错误路径
        missing = sorted(optional - visible)
        if lookup in missing:
            raise DbError(f"{table} 的查找字段 {lookup} 不可见或不存在，已停止查询")
        return missing

    def _measure(self, table, field, mode, start, count, fn):
        self._timer = [0.0, 0.0, 0.0]
        before = perf_counter()
        try:
            rows = fn()
        except Exception as exc:
            self._record(table, field, mode, start, count, -1, before)
            if isinstance(exc, DbError):
                exc.metrics = self.metrics
            raise
        self._record(table, field, mode, start, count, len(rows), before)
        return rows

    def _record(self, table, field, mode, start, count, n, before):
        elapsed = perf_counter() - before
        execute, first, fetch = self._timer
        self.metrics.append(
            (
                table,
                field,
                mode,
                start + 1 if count else "",
                count,
                n,
                round(execute, 6),
                round(first, 6),
                round(fetch, 6),
                round(elapsed, 6),
                *self.input_span,
            )
        )
        self._timer = None

    def _read(self, sql, params, on_rows=None, cancel_event=None):
        check_cancelled(cancel_event)
        sql = readonly.driver_sql(sql)
        conn = self._connection
        check_cancelled(cancel_event)
        cursor = None
        try:
            t0 = perf_counter()
            cursor = conn.cursor()
            if params:
                cursor.execute(sql, list(params))
            else:
                cursor.execute(sql)
            check_cancelled(cancel_event)
            if self._timer is not None:
                self._timer[0] = perf_counter() - t0
            if cursor.description is None:
                raise DbError("只读查询未返回结果集")

            cols = [d[0] for d in cursor.description]
            if len(set(cols)) != len(cols):
                raise DbError("数据库返回重名字段，已停止读取以免覆盖")
            count = 0
            size = min(10_000, max(32, 120_000 // max(1, len(cols))))
            while True:
                check_cancelled(cancel_event)
                t1 = perf_counter()
                batch = cursor.fetchmany(size)
                if self._timer is not None:
                    self._timer[2] += perf_counter() - t1
                    if not count:
                        self._timer[1] = perf_counter() - t0
                check_cancelled(cancel_event)
                if not batch:
                    break
                count += len(batch)
                if on_rows:
                    on_rows(count)
                yield cols, batch
                del batch
        except CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DbError(f"SQL 执行失败：{exc}\n语句：{sql[:800]}") from exc
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:  # noqa: BLE001
                    pass

    # ---- 分Bin / 时间查询专用 ----

    def fetch_latest_by_sn(
        self, table: str, sn_field: str, sn_value: str, fields: list[str]
    ) -> dict[str, Any] | None:
        """按 SN 点查单表，取 TestTime 最新的一条。"""
        found, failures = self.fetch_latest_code_rows(table, sn_field, [sn_value], fields)
        if sn_value in failures:
            raise DbError(failures[sn_value])
        return found.get(sn_value)

    def _get_code_key_info(self, table: str, field: str) -> dict:
        """读取查找列的类型、排序规则和可用于等值匹配的索引首列。"""
        cache_key = (table, field)
        if cache_key not in self._code_key_info:
            sql = readonly.KEY_INFO
            try:
                rows = self.execute(sql, [target_name(table), field])
            except DbError:
                rows = []
            self._code_key_info[cache_key] = rows[0] if rows else {}
        return self._code_key_info[cache_key]

    def fetch_latest_code_rows(
        self,
        table: str,
        field: str,
        keys: Iterable[str],
        fields: list[str],
    ) -> tuple[dict[str, dict], dict[str, str]]:
        """按输入键返回最新记录和各批次的错误，保留数据库的字符比较语义。

        SQL 返回输入位置，所以即使库的排序规则忽略大小写，也能把结果对应到原始输入码。
        """
        unique = list(dict.fromkeys(keys))
        if not unique:
            return {}, {}

        fields = list(dict.fromkeys([*fields, "TestTime"]))
        info = self._get_code_key_info(table, field)
        indexed = bool(info.get("indexed"))
        collation = _key_collation(info)
        use_json = bool(
            collation
            and not indexed
            and (info.get("compatibility_level") or 0) >= 130
            and len(unique) > CODE_LOOKUP_BATCH_SIZE
        )
        batch_size = CODE_LOOKUP_SCAN_BATCH_SIZE if use_json else CODE_LOOKUP_BATCH_SIZE
        found: dict[str, dict] = {}
        errors: dict[str, str] = {}
        offset = 0
        size = batch_size
        while offset < len(unique):
            start = offset
            batch = unique[start : start + size]
            offset += len(batch)
            sql, params = _latest_code_query(
                table,
                field,
                fields,
                batch,
                indexed=indexed,
                use_json=use_json,
                collation=collation,
                data_type=info.get("data_type") or "",
            )
            try:
                mode = "JSON取最新" if use_json else "参数取最新"
                rows = self._measure(
                    table, field, mode, start, len(batch), lambda: self.execute(sql, params)
                )
            except DbError as exc:
                detail = str(exc).split("\n语句：", 1)[0]
                message = f"{table}.{field} 批量查找失败：{detail}"
                errors.update(dict.fromkeys(batch, message))
                continue
            if indexed:
                elapsed = self.metrics[-1][9]
                if elapsed > 4 or len(rows) * len(fields) > 800_000:
                    size = max(min(batch_size, 125), size // 2)
                elif elapsed < 1:
                    size = min(batch_size, size + max(1, size // 4))
            groups = {}
            for row in rows:
                i = row.pop("_lookup_ordinal")
                if not isinstance(i, int) or not 0 <= i < len(batch):
                    raise DbError("数据库查询序号异常")
                groups.setdefault(batch[i], []).append(row)
            for key, candidates in groups.items():
                row, note = select_latest(candidates, table + "." + field)
                if isinstance(note, Conflict):
                    errors[key] = note
                else:
                    if note and "TestTime" in row:
                        row["_audit"] = note
                    found[key] = row
        return found, errors

    def iter_code_match_batches(
        self,
        table,
        field,
        keys,
        fields,
        batch_size,
        cancel_event=None,
        keep_latest=False,
        group_all=False,
    ):
        """数据库按输入序号匹配。只取最新时保留并列证据和原始计数。"""
        if not keys:
            return
        info = self._get_code_key_info(table, field)
        collation = _key_collation(info)
        use_json = bool(
            not info.get("indexed")
            and (info.get("compatibility_level") or 0) >= 130
            and len(keys) > batch_size
        )
        size = MULTI_TABLE_SCAN_BATCH_SIZE if use_json else batch_size
        missing = self.missing_fields(table, fields, field)
        ceiling = min(size, max(5000, 600_000 // max(1, len(fields)))) if use_json else size
        size = ceiling
        start = 0
        while start < len(keys):
            check_cancelled(cancel_event)
            batch = keys[start : start + size]
            sql, params = _latest_code_query(
                table,
                field,
                fields,
                batch,
                indexed=bool(info.get("indexed")),
                use_json=use_json,
                collation=collation,
                data_type=info.get("data_type") or "",
                latest="counted" if keep_latest else False,
                missing=missing,
            )
            started = perf_counter()
            opts = {} if cancel_event is None else {"cancel_event": cancel_event}
            mode = ("JSON 集合查找" if use_json else "参数批查") + ("·最新" if keep_latest else "")
            collector = MatchGroups(batch, fields) if group_all and not keep_latest else None
            if collector is not None:
                opts["groups"] = collector
            try:
                rows = self._measure(
                    table, field, mode, start, len(batch), lambda: self.execute(sql, params, **opts)
                )
                if (
                    self._conn is not None
                    and not isinstance(rows, MatchGroups)
                    and any("_lookup_ordinal" not in row for row in rows)
                ):
                    raise DbError("匹配结果缺少输入序号，已中止以避免错行")
                if keep_latest and self._conn is not None and any("_match_count" not in r for r in rows):
                    raise DbError("未返回原始匹配数，已停止查询")
                elapsed = perf_counter() - started
                # 依据实际返回量调整下一批。限制无索引场景的缩批幅度，避免大量重复扫描。
                cells = len(rows) * len(fields)
                if cells > 800_000 or (info.get("indexed") and elapsed > 4):
                    size = max(min(ceiling, 5000 if use_json else 125), size // 2)
                elif cells < 300_000 and (use_json or elapsed < 1):
                    size = min(ceiling, size + max(1, size // 4))
                start += len(batch)
                yield batch, rows, mode, elapsed
            finally:
                if collector is not None:
                    collector.close()
            del rows

    def inspect_schema(self, registry):
        """一次读取可见目录；不可见与不存在无法用只读账号区分。"""
        sql = readonly.SCHEMA
        visible = {}
        for row in self.execute(sql):
            visible.setdefault(row["tbl"], {})[row["col"]] = row["tp"]
        report = []
        for table in registry.tables:
            name = table["name"]
            cols = visible.get(name)
            if not cols:
                report.append((name, "表不可见或不存在", ""))
                continue
            expected = set(table["fields"])
            for col in sorted(expected - cols.keys()):
                report.append((name, "缺少或大小写不一致", col))
            for col in sorted(cols.keys() - expected):
                report.append((name, "未注册字段", col))
            if cols.get("TestTime") not in ("datetime", "datetime2", "smalldatetime"):
                report.append((name, "核对时间类型", str(cols.get("TestTime"))))
        return report

    def fetch_all_by_field(
        self, table: str, field: str, value: str, fields: list[str]
    ) -> list[dict[str, Any]]:
        """按某字段精确匹配，返回全部匹配行（用于自定义查询的“全部返回”模式）。"""
        sql = readonly.columns_query(table, fields, field)
        return self.execute(sql, [value])

    def fetch_by_field_in(
        self, table: str, field: str, values: list[str], fields: list[str], cancel_event: Any = None
    ) -> list[dict[str, Any]]:
        """按某字段 IN (...) 批量查询，返回全部匹配行。

        用于自定义查询的批量优化：一次查询一批码（而非逐条点查），
        避免对无索引字段做大量全表扫描。调用方负责把 values 分批（每批 ≤ 1000）。
        """
        if not values:
            return []
        sql = readonly.columns_query(table, fields, field, len(values))
        return self.execute(sql, list(values), cancel_event=cancel_event)

    def fetch_all_columns(
        self, table: str, fields: list[str], on_rows: Any = None, cancel_event: Any = None
    ) -> list[dict[str, Any]]:
        """读取整张表的指定列（一次全表扫描，用于无索引字段的内存查找）。

        on_rows: 可选进度回调，参数为累计已取行数。
        cancel_event: 可选 threading.Event；置位时中止取数并抛 CancelledError。
        """
        sql = readonly.columns_query(table, fields)
        return self.execute(sql, on_rows=on_rows, cancel_event=cancel_event)

    def count_rows_estimate(self, table: str) -> int:
        """估算表行数（读 sys.partitions 元数据，O(1)，不扫描数据）。

        仅用于界面进度条显示“已读取 N / 总数”，不影响查询结果。失败返回 0。
        """
        try:
            sql = readonly.ESTIMATE
            rows = self.execute(sql, [f"dbo.{table}"])
            return int(rows[0].get("n") or 0) if rows else 0
        except Exception:  # noqa: BLE001
            return 0

    def fetch_by_time(
        self,
        table: str,
        fields: list[str],
        start,
        end,
        sn_filter: str | None,
        limit: int,
        on_rows: Any = None,
        stream=False,
    ):
        """按 TestTime 范围查询，可选 SN 模糊过滤，限制行数。

        start/end 为 Python datetime，直接作为 datetime 参数与库内 TestTime(datetime) 比较。
        on_rows: 可选进度回调，参数为累计已取行数。
        """
        sql, params = readonly.time_query(
            table, fields, self.missing_fields(table, fields), start, end, sn_filter, limit
        )
        if not stream:
            return self.execute(sql, params, on_rows=on_rows)

        def batches():
            self._timer = [0.0, 0.0, 0.0]
            before = perf_counter()
            count = 0
            try:
                for cols, batch in self._read(sql, params, on_rows):
                    if cols != list(fields):
                        raise DbError("时间查询返回列与请求不一致，已中止以避免错列")
                    count += len(batch)
                    yield batch
            except Exception:
                count = -1
                raise
            finally:
                self._record(table, "TestTime", "时间范围", 0, 0, count, before)

        return batches()
