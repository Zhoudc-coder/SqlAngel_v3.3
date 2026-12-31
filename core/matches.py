"""按数据库返回的输入位置整理，跨批只保留仍需再次展开的码。"""

from collections import Counter
from time import perf_counter

from db.connection import check_cancelled
from db.groups import MatchGroups
from db.selection import group_matches

from .convert import make_row_formatter, DATETIME_FIELDS, format_cell
from .query_stats import BatchTimings
from .storage import RowStore
from .trace import as_record, resolve_matches


def tuple_formatter(cols, output, epoch):
    positions = [cols.index(name) for name in output]
    dates = [(i, name) for i, name in enumerate(output) if name in DATETIME_FIELDS]
    if not dates and positions == list(range(2, len(cols))):
        return lambda row: row[2:]

    def project(row):
        values = [row[i] for i in positions]
        for i, name in dates:
            values[i] = format_cell(name, values[i], epoch)
        return values

    return project


def collect_all(records, key, field_pos, output, format_row, cancel):
    # 单个查询值（如 Result）也可能命中大量行，不能把整组字典常驻内存。
    if not records:
        return (), ("未命中", 0, "", "")
    if isinstance(records, list) and len(records) == 1:
        raw = records[0]
        original = str(raw[field_pos])
        meta = (
            ("完整命中", 1, "", "")
            if original == key
            else ("命中有提示", 1, "", "数据库匹配原值 " + original[:250])
        )
        return (format_row(raw),), meta
    rows = RowStore(len(output))
    originals = {}
    for raw in records:
        if len(rows) % 1000 == 0:
            check_cancelled(cancel)
        if len(originals) < 251:
            originals[str(raw[field_pos])] = None
        rows.append(format_row(raw))
    if not rows:
        return [], ("未命中", 0, "", "")
    note = (
        ""
        if len(originals) == 1 and key in originals
        else "数据库匹配原值 " + "、".join(originals)[:250]
    )
    return rows.finish(), ("命中有提示" if note else "完整命中", len(rows), "", note)


def assemble(
    codes, unique, batches, field, output, latest, epoch, report, cancel=None, custom=False, missing=()
):
    remaining = Counter(codes)
    pending = {}
    rows, trace, errors = RowStore(len(output) + 1), RowStore(7), []
    format_row = make_row_formatter(output, epoch)
    blank = [""] * len(output)
    timings = BatchTimings()
    processing = 0.0
    pos = 0
    for keys, found, mode, seconds in batches:
        check_cancelled(cancel)
        t0 = perf_counter()
        if not keys or keys != unique[timings.keys : timings.keys + len(keys)]:
            raise ValueError("查询批次与请求顺序不符，停止整理")
        index = None if isinstance(found, MatchGroups) else group_matches(keys, found, field)
        timings.add(len(keys), len(found), seconds, mode)
        if index is None:
            field_pos = found.cols.index(field)
            format_tuple = tuple_formatter(found.cols, output, epoch)
        for key in keys:
            if index is None:
                pending[key] = collect_all(
                    found.records(key), key, field_pos, output, format_tuple, cancel
                )
            else:
                candidates, meta = resolve_matches(key, index.get(key, []), latest, field)
                pending[key] = ([format_row(row) for row in candidates], meta)
            while pos < len(codes):
                if pos % 1000 == 0:
                    check_cancelled(cancel)
                code = codes[pos]
                if not code:
                    pos += 1
                    continue
                if code not in pending:
                    break
                matches, meta = pending[code]
                first = len(rows) + 1
                if not matches and custom and meta[0] == "关联冲突":
                    errors.append({"code": code, "error": meta[-1]})
                for values in matches or (blank,):
                    if cancel is not None and len(rows) % 1000 == 0:
                        check_cancelled(cancel)
                    rows.append([code, *values])
                if missing:
                    state, count, when, note = meta
                    meta = (
                        "部分命中" if state in ("完整命中", "命中有提示") else state,
                        count,
                        when,
                        " | ".join(filter(None, [note, "缺列或不可见，已留空 " + "、".join(missing)])),
                    )
                trace.append(as_record(code, meta, first, len(rows)))
                remaining[code] -= 1
                if not remaining[code]:
                    del pending[code]
                pos += 1
        del index, found
        processing += perf_counter() - t0
        report(timings.keys, len(unique), mode)
    check_cancelled(cancel)
    if timings.keys != len(unique) or any(codes[pos:]):
        raise ValueError("查询未覆盖全部输入，停止整理")
    return rows.finish(), trace.finish(), errors, timings, processing
