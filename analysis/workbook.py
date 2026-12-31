"""独立的分析工作簿。只新建文件，禁止覆盖既有业务导出。"""

import shutil
import tempfile


def percent(header):
    return header.endswith(("率", "占比"))


def export_report(rep, path, progress=None):
    import xlsxwriter

    from .files import local_path

    path = local_path(path)
    if path.suffix.lower() != ".xlsx":
        raise ValueError("请选择 .xlsx 文件")

    def write(sheet, i, j, v, fmt=None):
        if isinstance(v, str):
            rc = sheet.write_string(i, j, v, fmt)
        else:
            rc = sheet.write(i, j, v, fmt)
        if rc != 0:
            raise ValueError("报告超过 Excel 行数或单元格长度限制，未保存。")

    with tempfile.TemporaryFile() as buf:
        with xlsxwriter.Workbook(
            buf, {"constant_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
        ) as wb:
            head = wb.add_format(
                {"bold": True, "bg_color": "#F1E6CA", "font_color": "#614A29", "valign": "vcenter"}
            )
            text = wb.add_format({"text_wrap": True, "valign": "vcenter"})
            pct = wb.add_format({"num_format": "0.00%"})
            sh = wb.add_worksheet("概览")
            sh.set_column(0, 0, 23)
            sh.set_column(1, 1, 96)
            sh.freeze_panes(1, 0)
            lines = [
                ("SqlAngel", rep.title + " · 数据分析"),
                ("项目", rep.project),
                ("分析时间", rep.created),
                *rep.cards,
            ]
            lines.extend(("请复核", v) for v in rep.alerts)
            lines.extend(("统计范围", v) for v in rep.notes)
            lines.extend((s.title, s.note) for s in rep.sections)
            for i, (k, v) in enumerate(lines):
                sh.set_row(i, 42)
                write(sh, i, 0, k, head)
                write(sh, i, 1, v, text if i else head)
            for s in rep.sections:
                sh = wb.add_worksheet(s.title)
                sh.freeze_panes(1, 1)
                sh.set_row(0, 28)
                for j, h in enumerate(s.columns):
                    sh.set_column(
                        j,
                        j,
                        65
                        if h in ("字段", "说明", "采用时间", "输入码")
                        else 38
                        if h in ("来源", "目标列", "数据表", "时段", "取值", "识别码型")
                        else 18,
                    )
                    write(sh, 0, j, h, head)
                for i, row in enumerate(s.rows, 1):
                    for j, v in enumerate(row):
                        write(sh, i, j, v, pct if percent(s.columns[j]) else None)
                if s.rows:
                    sh.autofilter(0, 0, len(s.rows), len(s.columns) - 1)
                    if s.bar >= 0:
                        args = {"type": "data_bar", "bar_color": "#E7CE94"}
                        if percent(s.columns[s.bar]):
                            args.update(min_type="num", min_value=0, max_type="num", max_value=1)
                        sh.conditional_format(1, s.bar, len(s.rows), s.bar, args)
        buf.seek(0)
        with path.open("xb") as f:
            try:
                shutil.copyfileobj(buf, f)
            except Exception:
                f.close()
                path.unlink(missing_ok=True)
                raise
    return str(path)
