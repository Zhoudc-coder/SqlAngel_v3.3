"""读取表格、按物理列提取、记下每条输入的去向。"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .import_sn import _detect_has_header
from .multi_code import detect_code_type_by_header, detect_code_type_by_value


@dataclass
class Sheet:
    path: str
    name: str
    start: int
    rows: list
    issues: dict = field(default_factory=dict)

    def width(self):
        return max((len(row) for row in self.rows), default=0)

    def headers(self, header):
        row = self.rows[0] if self.rows and header else []
        return [
            str(row[i]).strip() if i < len(row) and row[i] is not None else ""
            for i in range(self.width())
        ]


def file_stamp(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns


def load_sheet(path, name="", preview=False):
    """预览只读取首个非空行起的八行。公式必须有缓存值。"""
    sheet = Sheet(str(path), name, 0, [])
    formulas = []

    def collect(rows, excel):
        for number, raw in enumerate(rows, 1):
            values = [c.value for c in raw] if excel else list(raw)
            if not sheet.start:
                if not any(v is not None and str(v).strip() for v in values):
                    continue
                sheet.start = number
            if excel and not preview:
                for col, cell in enumerate(raw):
                    if cell.data_type == "f":
                        formulas.append((number, col))
                    elif cell.data_type == "e":
                        sheet.issues[number, col] = "Excel 错误值"
            sheet.rows.append(values)
            if preview and len(sheet.rows) == 8:
                break

    if Path(path).suffix.lower() == ".csv":
        with open(path, encoding="utf-8-sig", newline="") as fh:
            collect(csv.reader(fh), False)
    else:
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=False)
        try:
            ws = wb[name]
            ws.reset_dimensions()
            collect(ws.iter_rows(), True)
        finally:
            wb.close()
        if formulas:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            try:
                ws = wb[name]
                ws.reset_dimensions()
                pending = set(formulas)
                for line, row in enumerate(ws.iter_rows(), 1):
                    for col, cell in enumerate(row):
                        if (line, col) not in pending:
                            continue
                        pending.remove((line, col))
                        sheet.rows[line - sheet.start][col] = cell.value
                        sheet.issues[line, col] = (
                            "公式无有效缓存"
                            if cell.data_type == "e" or cell.value is None
                            else "提示·公式使用缓存值"
                        )
                for line, col in pending:
                    sheet.issues[line, col] = "公式无有效缓存"
            finally:
                wb.close()
    return sheet


def preview_file(path, progress=None):
    stamp = file_stamp(path)
    names = [""]
    if Path(path).suffix.lower() != ".csv":
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True)
        try:
            names = [sheet.title for sheet in wb.worksheets]
        finally:
            wb.close()
    samples = [load_sheet(path, name, True) for name in names]
    if file_stamp(path) != stamp:
        raise ValueError("预览期间文件发生变化，请重新导入")
    if not any(s.rows for s in samples):
        raise ValueError("文件中没有数据")
    return stamp, samples


def read_confirmed(sample, stamp, progress=None):
    if file_stamp(sample.path) != stamp:
        raise ValueError("预览后文件已改变，请重新导入")
    full = load_sheet(sample.path, sample.name)
    if file_stamp(sample.path) != stamp or not full.rows:
        raise ValueError("读取期间文件发生变化或为空，请重新导入")
    return full


def suggest(sample, aliases, mode, rules=None):
    if not sample.rows:
        return False, 0
    header = _detect_has_header(sample.rows[0], aliases)
    headers = sample.headers(header)
    if mode in ("mt", "custom"):
        for i, h in enumerate(headers):
            if h.lower() == "sn":
                return header, i
    if mode == "bin":
        from .import_sn import detect_sn_column

        detected = detect_sn_column(headers, aliases)
    else:
        detected = detect_code_type_by_header(headers, aliases)
    if detected:
        return header, detected[0]
    detect = rules.detect if rules else detect_code_type_by_value
    hits = Counter(
        i
        for row in sample.rows[int(header) :]
        for i, c in enumerate(row)
        if c is not None
        and (kind := detect(str(c)))
        and (mode != "bin" or kind in ("Bracket_SN", "CS_SN"))
    )
    return header, hits.most_common(1)[0][0] if hits else 0


@dataclass
class Source:
    title: str
    codes: list
    lines: list
    skipped: list
    notes: dict
    duplicates: int
    dedup: bool

    def summary(self):
        counts = Counter(s[2] for s in self.skipped)
        return (
            f"{self.title} · 原始 {len(self.lines) + len(self.skipped):,} 行，"
            f"重复 {self.duplicates:,}，提交 {len(self.codes):,}，提示 {len(self.notes)} "
            + " ".join(f"{k} {v:,}" for k, v in counts.items())
        )


def extract(sheet, header, column, dedup=False):
    manual = not sheet.path
    headers = sheet.headers(header)
    title = (
        "手动输入"
        if manual
        else f"{Path(sheet.path).name} / {sheet.name or 'CSV'} / 第{column + 1}列 {headers[column] if column < len(headers) else ''}"
    )
    src = Source(title, [], [], [], {}, 0, dedup)
    seen = {}
    for i, row in enumerate(sheet.rows):
        if i == 0 and header:
            continue
        n = i + sheet.start
        v = row[column] if column < len(row) else None
        raw = "" if v is None else str(v)
        code = raw.strip()
        msg = sheet.issues.get((n, column), "")
        if msg and not msg.startswith("提示"):
            src.skipped.append((n, raw, "异常输入", msg))
            continue
        if not code:
            src.skipped.append((n, raw, "空值", "未提交"))
            continue
        if len(code.splitlines()) > 1 or "\0" in code:
            src.skipped.append((n, raw, "异常输入", "单元格包含换行"))
            continue
        if isinstance(v, (int, float)) and abs(v) >= 10**15:
            src.skipped.append((n, raw, "异常输入", "Excel 长数值可能失真，请以文本格式重新提供"))
            continue
        if code in seen:
            src.duplicates += 1
            if dedup:
                src.skipped.append((n, code, "合并重复", f"同源行 {seen[code]}"))
                continue
        if raw != code:
            msg += " 已去除输入首尾空白"
        if isinstance(v, (int, float)):
            msg += " 数值单元格，请核对前导零"
        if msg:
            src.notes[n] = msg
        seen.setdefault(code, n)
        src.codes.append(code)
        src.lines.append(n)
    return src


def manual_source(text, dedup=False):
    return extract(Sheet("", "", 1, [[v] for v in text.splitlines()]), False, 0, dedup)


def deduplicate(src):
    seen = {}
    out = Source(src.title, [], [], list(src.skipped), src.notes, src.duplicates, True)
    for code, n in zip(src.codes, src.lines):
        if code in seen:
            out.skipped.append((n, code, "合并重复", f"同源行 {seen[code]}"))
        else:
            seen[code] = n
            out.codes.append(code)
            out.lines.append(n)
    return out
