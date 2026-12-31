"""核对记录与正式结果分离。输出范围按业务数据行计数，从 1 开始。"""

from __future__ import annotations

from collections import Counter
from typing import NamedTuple

from db.selection import Conflict, select_latest, timestamp


class Record(NamedTuple):
    code: str
    status: str
    first: int
    last: int
    matches: object = ""
    when: str = ""
    detail: str = ""


def join_notes(notes):
    return " | ".join(dict.fromkeys(x for x in notes if x))


def summarize(result):
    counts = Counter()
    for table in result.get("tables", [result]):
        counts.update(e.status for e in table.get("trace", []))
    return counts


def resolve_matches(key, matches, latest, label):
    count = len(matches)
    if not count:
        return [], ("未命中", 0, "", "")
    if latest and "_match_count" in matches[0]:
        total = matches[0]["_match_count"]
        if (
            type(total) is not int
            or total < count
            or (total > count and count < 2)
            or any(r.get("_match_count") != total for r in matches)
        ):
            raise ValueError("原始匹配数与返回记录不符，停止输出")
        count = total
    notes = []
    times = ""
    if latest:
        chosen, note = select_latest(matches, label, ("_lookup_ordinal",))
        if isinstance(note, Conflict):
            return [], ("关联冲突", count, "", note)
        if note:
            notes.append(note)
        matches = [chosen]
        times = timestamp(chosen)
    if any(str(r.get(label)) != key for r in matches):
        notes.append(
            "数据库匹配原值 " + "、".join(dict.fromkeys(str(r.get(label)) for r in matches))[:250]
        )
    return matches, ("命中有提示" if notes else "完整命中", count, times, join_notes(notes))


def as_record(key, info, first, last):
    state, count, when, msg = info
    return Record(key, state, first, last, count, when, msg)
