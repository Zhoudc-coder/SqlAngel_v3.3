"""应用内唯一的 SQL 模板库。只接受结构化参数，不接收自定义 SQL 片段。"""

from __future__ import annotations

import json
from functools import lru_cache
import re
from typing import Any


class DbError(Exception):
    """数据库错误（连接失败、驱动缺失、SQL 失败等）。"""


class _Select(str):
    """仅供下面的模板构造，拼接或替换后自动失去执行资格。"""

    __slots__ = ()

    def __new__(cls, *_):
        raise TypeError("仅允许使用内置查询模板")


def driver_sql(statement: _Select) -> str:
    # 公共执行入口和流式读取必须在申请连接之前调用这里。
    if type(statement) is not _Select:
        raise DbError("只读保护：拒绝执行非内置查询。")
    return str(statement)


# 除已转义的标识符、固定 N'dbo' 和排序规则外，仅允许模板实际使用的词和标点。
# 新增模板需在这里审阅语法。此处无需解析任意 T-SQL，外部字符串一律不进入构造器。
_WORDS = frozenset(
    """
SELECT AS ok name FROM sys columns WHERE object_id OBJECT_ID TYPE_NAME c
system_type_id data_type collation_name compatibility_level databases database_id DB_ID
CASE WHEN EXISTS indexes i JOIN index_columns ic ON AND index_id column_id key_ordinal
type IN has_filter is_disabled is_hypothetical THEN ELSE END indexed t tbl col tp tables
schemas s schema_id SUM p n rows partitions NULL CONVERT varchar nvarchar int max OPENJSON
k VALUES DESC COUNT_BIG OVER PARTITION BY RANK ORDER INNER ranked hit CROSS APPLY TOP
WITH TIES HASH LIKE
""".split()
)
_TOKEN = re.compile(
    r"\[(?:[^\]]|\]\])*\]|N'dbo'|COLLATE [A-Za-z0-9_]+|[A-Za-z_][A-Za-z_0-9]*|[0-9]+|[ (),?.*<>=]+"
)


# 缓存仅含表名、列名、占位符的模板，不保留查询码、时间或结果。
@lru_cache(maxsize=64)
def _compile(sql: str) -> _Select:
    if not sql.startswith("SELECT ") or "\x00" in sql:
        raise DbError("只读保护：查询格式无效。")
    i = 0
    while i < len(sql):
        token = _TOKEN.match(sql, i)
        if not token:
            raise DbError("只读保护：查询出现未批准的符号。")
        word = token.group()
        if (
            (word[0].isalpha() or word[0] == "_")
            and word not in _WORDS
            and word != "N'dbo'"
            and not word.startswith("COLLATE ")
        ):
            raise DbError("只读保护：查询出现未批准的操作。")
        i = token.end()
    return str.__new__(_Select, sql)


PROBE = _compile("SELECT 1 AS ok")

VISIBLE = _compile("SELECT name FROM sys.columns WHERE object_id=OBJECT_ID(?)")

KEY_INFO = _compile(
    "SELECT TYPE_NAME(c.system_type_id) AS data_type, c.collation_name, "
    "(SELECT compatibility_level FROM sys.databases WHERE database_id = DB_ID()) "
    "AS compatibility_level, CASE WHEN EXISTS ("
    "SELECT 1 FROM sys.indexes AS i JOIN sys.index_columns AS ic "
    "ON ic.object_id = i.object_id AND ic.index_id = i.index_id "
    "WHERE i.object_id = c.object_id AND ic.column_id = c.column_id "
    "AND ic.key_ordinal = 1 AND i.type IN (1, 2) AND i.has_filter = 0 "
    "AND i.is_disabled = 0 AND i.is_hypothetical = 0"
    ") THEN 1 ELSE 0 END AS indexed "
    "FROM sys.columns AS c WHERE c.object_id = OBJECT_ID(?) AND c.name = ?"
)

SCHEMA = _compile(
    "SELECT t.name AS tbl, c.name AS col, TYPE_NAME(c.system_type_id) AS tp "
    "FROM sys.tables t JOIN sys.schemas s ON t.schema_id=s.schema_id "
    "JOIN sys.columns c ON c.object_id=t.object_id WHERE s.name=N'dbo'"
)

ESTIMATE = _compile(
    "SELECT SUM(p.rows) AS n FROM sys.partitions p "
    "WHERE p.object_id = OBJECT_ID(?) AND p.index_id IN (0, 1)"
)

INDEXED_FIELDS = _compile(
    "SELECT c.name FROM sys.indexes i "
    "JOIN sys.index_columns ic ON i.object_id = ic.object_id "
    "AND i.index_id = ic.index_id "
    "JOIN sys.columns c ON ic.object_id = c.object_id "
    "AND ic.column_id = c.column_id "
    "WHERE i.object_id = OBJECT_ID(?) AND ic.key_ordinal = 1 "
    "AND i.is_disabled = 0 AND i.is_hypothetical = 0 AND i.has_filter = 0"
)


def quote_ident(name: str) -> str:
    """把字段名/表名包成 SQL Server 的方括号标识符，转义内部右括号。"""
    if type(name) is not str or not name or "\x00" in name:
        raise DbError("表名或字段名无效")
    return "[" + name.replace("]", "]]") + "]"


def _code_value_type(keys: list[str], data_type: str) -> str:
    # ASCII 短码可安全使用 varchar，避免把 varchar 索引列转成 Unicode。
    if data_type in ("varchar", "char") and all(k.isascii() and len(k) <= 128 for k in keys):
        return "varchar(128)"
    return "nvarchar(128)" if all(len(k) <= 64 for k in keys) else "nvarchar(max)"


def target_name(name):
    return "[dbo]." + quote_ident(name)


def projection(fields, missing=()):
    # 在驱动将 datetime2(7) 舍入到 Python 微秒前保留 SQL 原始时间精度。
    parts = []
    for field in fields:
        ref = "NULL" if field in missing else "t." + quote_ident(field)
        if field in ("TestTime", "StartTime", "EndTime"):
            ref = f"CONVERT(varchar(40), {ref}, 126)"
        parts.append(ref + " AS " + quote_ident(field))
    return ", ".join(parts)


def _latest_code_query(
    table: str,
    field: str,
    fields: list[str],
    keys: list[str],
    *,
    indexed: bool,
    use_json: bool,
    collation: str,
    data_type: str,
    latest=True,
    missing=(),
) -> tuple[_Select, list[str]]:
    """所有模式都由数据库完成匹配并带回输入序号。"""
    target = target_name(table)
    columns = ", ".join(quote_ident(f) for f in fields)
    qualified_columns = projection(fields, missing)
    key_type = _code_value_type(keys, data_type)

    input_key = "k.[code]"
    if use_json:
        key_source = (
            "(SELECT CONVERT(int, [key]) AS [ordinal], [value] AS [code] "
            "FROM OPENJSON(CONVERT(nvarchar(max), ?))) AS k"
        )
        input_key = f"CONVERT({key_type}, {input_key})"
        params = [json.dumps(keys, ensure_ascii=True, separators=(",", ":"))]
    else:
        # 派生表中的每个码只占用一个 ODBC 参数，输入位置由程序生成。
        values = ", ".join(f"({i}, CONVERT({key_type}, ?))" for i in range(len(keys)))
        key_source = f"(VALUES {values}) AS k([ordinal], [code])"
        params = keys
    if collation:
        if type(collation) is not str or not re.fullmatch(r"[A-Za-z0-9_]+", collation):
            raise DbError("排序规则无效")
        input_key += f" COLLATE {collation}"
    match = f"t.{quote_ident(field)} = {input_key}"
    order = "t.[TestTime] DESC"
    if latest == "counted":
        # 保留最新并列行和上一时间作为证据。计数取筛选前的全部行。
        sql = (
            f"SELECT [_lookup_ordinal], {columns}, [_match_count] FROM ("
            f"SELECT k.[ordinal] AS [_lookup_ordinal], {qualified_columns}, "
            "COUNT_BIG(*) OVER (PARTITION BY k.[ordinal]) AS [_match_count], "
            f"RANK() OVER (PARTITION BY k.[ordinal] ORDER BY {order}) AS [_lookup_rank] "
            f"FROM {key_source} INNER JOIN {target} AS t ON {match}"
            ") AS ranked WHERE [_lookup_rank] <= 2"
        )
    elif not latest:
        sql = (
            f"SELECT k.[ordinal] AS [_lookup_ordinal], {qualified_columns} "
            f"FROM {key_source} INNER JOIN {target} AS t ON {match}"
        )
    elif indexed or len(keys) == 1:
        sql = (
            f"SELECT k.[ordinal] AS [_lookup_ordinal], hit.* FROM {key_source} "
            f"CROSS APPLY (SELECT TOP (2) WITH TIES {qualified_columns} FROM {target} AS t "
            f"WHERE {match} ORDER BY {order}) AS hit"
        )
    else:
        # 无索引时对整批键做哈希连接，避免给每个键关联执行一次表扫描。
        sql = (
            f"SELECT [_lookup_ordinal], {columns} FROM ("
            f"SELECT k.[ordinal] AS [_lookup_ordinal], {qualified_columns}, "
            f"RANK() OVER (PARTITION BY k.[ordinal] ORDER BY {order}) AS [_lookup_rank] "
            f"FROM {key_source} INNER HASH JOIN {target} AS t ON {match}"
            ") AS ranked WHERE [_lookup_rank] <= 2"
        )
    return _compile(sql), params


def columns_query(table, fields, field=None, count=None):
    cols = ", ".join(quote_ident(f) for f in fields)
    sql = f"SELECT {cols} FROM {target_name(table)}"
    if field is not None:
        if count is None:
            condition = "= ?"
        else:
            placeholders = ", ".join("?" for _ in range(count))
            condition = f"IN ({placeholders})"
        sql += f" WHERE {quote_ident(field)} {condition}"
    return _compile(sql)


def time_query(table, fields, missing, start, end, sn_filter, limit):
    cols = projection(fields, missing)
    top = f"TOP ({int(limit)}) " if (limit and int(limit) > 0) else ""
    sql = (
        f"SELECT {top}{cols} FROM {target_name(table)} AS t "
        f"WHERE {quote_ident('TestTime')} >= ? AND {quote_ident('TestTime')} < ?"
    )
    params: list[Any] = [start, end]
    # 只做用户可选的 SN 模糊过滤；不做任何行级过滤/去重，保证数据完整
    if sn_filter:
        sql += f" AND {quote_ident('SN')} LIKE ?"
        params.append(sn_filter)
    sql += f" ORDER BY t.{quote_ident('TestTime')}"
    return _compile(sql), params
