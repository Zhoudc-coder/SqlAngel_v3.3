"""同一键的最新记录判定，保留时间并列和残留记录的证据。"""

from __future__ import annotations

from datetime import datetime


class Conflict(str):
    """无法判定唯一记录，区别于数据库错误。"""


def timestamp(row):
    t = row.get("TestTime")
    if isinstance(t, datetime):
        return t.isoformat(sep=" ", timespec="microseconds")
    return str(t).replace("T", " ") if t is not None else ""


def sort_key(row):
    t = row.get("TestTime")
    return (False, "") if t is None or t == "" else (True, t)


def select_latest(rows, label="", ignore=()):
    """返回原始业务行、提示或冲突；只比较查询涉及的列。"""
    if not rows:
        return None, ""
    best = max(rows, key=sort_key)
    when = timestamp(best)
    if len(rows) == 1:
        return best, "" if when else f"{label} 缺少 TestTime，只有一条候选"
    top = [r for r in rows if sort_key(r) == sort_key(best)]
    if len(top) > 1:
        fields = sorted({f for r in top for f in r if f not in ignore and not f.startswith("_audit")})
        diff = [f for f in fields if any(r.get(f) != best.get(f) for r in top)]
        if diff:
            evidence = "、".join(
                f"{f}=" + "/".join(sorted({str(r.get(f))[:80] for r in top})[:4]) for f in diff[:5]
            )
            return None, Conflict(
                f"{label} 最新时间 {when or '为空'} 并列 {len(top)} 条，冲突字段 {evidence}"
            )
        return best, f"{label} 最新时间 {when or '为空'} 并列，所查字段一致"
    old = max((r for r in rows if r is not best), key=sort_key)
    return best, f"{label} 存在历史记录，按最新时间 {when} 取值，上一时间 {timestamp(old) or '为空'}"


def group_matches(chunk, rows, field):
    """生产查询按数据库返回的序号归属。兼容旧客户端的精确匹配。"""
    keys = set(chunk)
    index = {}
    for row in rows:
        if "_lookup_ordinal" in row:
            i = row["_lookup_ordinal"]
            if not isinstance(i, int) or not 0 <= i < len(chunk):
                raise ValueError("数据库返回了无效输入序号，停止整理")
            key = chunk[i]
        else:
            key = row.get(field)
            if key is None or str(key) not in keys:
                continue
            key = str(key)
        index.setdefault(key, []).append(row)
    return index
