"""独立文件入口。只处理所选本地文件中的值，拒绝 URL 与 UNC 路径。"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from .engine import Context, Report
from .fields import FieldAnalysis, blank


def local_path(path):
    name = str(path)
    if "://" in name or name.replace("\\", "/").startswith("//"):
        raise ValueError("请先将文件放在本机磁盘，禁止使用网址或网络共享地址。")
    p = Path(path)
    import os

    if os.name == "nt":
        import ctypes

        if ctypes.windll.kernel32.GetDriveTypeW(str(p.absolute().anchor)) == 4:
            raise ValueError("请勿使用映射的网络驱动器。")
    return p


def _tables(stream, extension, encoding):
    if extension == ".csv":
        with io.TextIOWrapper(stream, encoding=encoding, newline="") as text:
            line = text.readline()
            text.seek(0)
            yield (
                "CSV",
                csv.reader(
                    text, delimiter="\t" if line.count("\t") > line.count(",") else ",", strict=True
                ),
            )
        return
    import openpyxl

    book = openpyxl.load_workbook(stream, read_only=True, data_only=False, keep_links=False)

    def records(ws):
        ws.reset_dimensions()
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type in ("e", "f"):
                    raise ValueError(
                        f"{ws.title} 的 {cell.coordinate} 含公式或错误值。请使用仅含值的导出文件。"
                    )
            yield [cell.value for cell in row]

    try:
        for ws in book.worksheets:
            if ws.sheet_state == "visible":
                yield ws.title, records(ws)
    finally:
        book.close()


def analyze_file(path, bounds, stop=None, encoding="utf-8-sig", null_as_blank=False, progress=None):
    p = local_path(path)
    ext = p.suffix.lower()
    if ext not in (".csv", ".xlsx"):
        raise ValueError("仅支持 CSV 或 XLSX 文件")
    analysis = FieldAnalysis(Context("本机文件", shifts=bounds), "file")
    rep = Report("离线分析", p.name)
    rep.notes.append(
        "仅按原始文件中的数据行统计。首行为字段名，空行不计，保留重复记录。无法从普通文件识别未命中占位行或还原查询核对状态。"
    )
    rep.notes.append("仅分析可见工作表。请使用文本型 SN，Excel 已丢失的前导零或精度无法恢复。")
    if null_as_blank:
        rep.notes.append("导入时将独立的文本 NULL 视为空白，忽略大小写及两端空格。")
    total = 0
    summary = []
    fields = []
    before = p.stat()
    with p.open("rb") as stream:
        tables = _tables(stream, ext, encoding)
        try:
            for name, rows in tables:
                first = next(rows, None)
                if not first:
                    continue
                headers = [str(v).strip() if v is not None else "" for v in first]
                if not all(headers) or len(set(headers)) != len(headers):
                    raise ValueError(f"{name} 首行存在空白或重复字段，无法可靠区分列。")
                scan = analysis.table(name, headers, 0)
                for n, row in enumerate(rows, 1):
                    if stop and stop.is_set():
                        raise InterruptedError("已停止")
                    if not row or all(blank(v) for v in row):
                        continue
                    if ext == ".xlsx" and len(row) < len(headers):
                        row.extend([None] * (len(headers) - len(row)))
                    if len(row) != len(headers):
                        raise ValueError(f"{name} 数据行 {n} 与表头列数不一致，已停止。")
                    if null_as_blank:
                        row = [
                            None if isinstance(v, str) and v.strip().upper() == "NULL" else v for v in row
                        ]
                    scan.consume(row, n)
                    total += 1
                    if progress and total % 4096 == 0:
                        progress(total, 0, name)
                scan.finish()
                summary.append([name, scan.rows, len(headers)])
                for _, col in scan.use:
                    fields.append(
                        [
                            name,
                            col.name,
                            col.filled,
                            scan.rows - col.filled,
                            col.filled / scan.rows if scan.rows else None,
                        ]
                    )
        finally:
            tables.close()
    after = p.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (
        after.st_size,
        after.st_mtime_ns,
        after.st_ino,
    ):
        raise ValueError("文件在读取期间发生变化，未生成报告。")
    if not summary:
        raise ValueError("未发现可用表头")
    rep.cards = [
        ("数据表", len(summary)),
        ("数据行", total),
        ("Bin 文本", sum(r[5] for r in analysis.bins)),
        ("0 或 999", sum(r[3] + r[4] for r in analysis.flags)),
    ]
    analysis.publish(rep)
    rep.add(
        "字段完整性", "来源 字段 非空 空白 填充率", fields, "按各工作表非空数据行计数，排除时间列。", 4, 1
    )
    rep.add("文件概览", "工作表 记录数 总列数", summary, "读取可见工作表中的原始值，不补查数据库。")
    return rep
