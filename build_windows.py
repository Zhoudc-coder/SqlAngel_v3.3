"""用 Windows x64 Python 3.12 打包。只读取内置资源，不访问任何数据库。"""
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ASSETS = (
    "data/access.json", "data/bin_mapping.json", "data/tables.json",
    "data/m2590.json", "data/m2590_keys.json", "data/ui/SqlAngel.ico",
    "data/ui/SqlAngel.png", "data/ui/wings.svg", "data/ui/check.svg",
    "data/ui/date.svg", "data/ui/up.svg", "data/ui/down.svg",
)


def preflight():
    for name in ASSETS:
        if not (ROOT / name).is_file():
            raise FileNotFoundError(name)
    from config.projects import new_project
    from core.registry import Registry
    from credentials import read_records
    from db.readonly import columns_query, driver_sql
    from gui.access import AccessDialog
    from gui.main_window import MainWindow
    from gui.projects import ProjectDialog
    import pyodbc
    import openpyxl
    import xlsxwriter
    from PySide6.QtWidgets import QApplication
    from gui.style import apply_theme

    records = read_records()
    for scope in ("login", "project"):
        record = records[scope]
        if len(bytes.fromhex(record["salt"])) != 16 or len(bytes.fromhex(record["digest"])) != 32:
            raise ValueError(f"Invalid credential record for {scope}")
    for pid, count in (("p1", 52), ("p2", 50)):
        registry = Registry(new_project(pid, pid))
        if len(registry.tables) != count or len(registry.default_keys) != 12:
            raise ValueError(f"Invalid table or Bin configuration for {pid}")
        targets = dict(registry.labels)
        if targets["SN48"] != "明码（AH_SN，48位SN）" or ("ARM_BASE_M2590P316__Sn" in targets) != (pid == "p2"):
            raise ValueError("Unexpected conversion mapping")
        if pid == "p2" and registry.codes.detect("DEMO00015") != "ARM_BASE_M2590P316__Sn":
            raise ValueError("P316 rule missing")
        for table in registry.tables:
            driver_sql(columns_query(table["name"], table["fields"]))
    app = QApplication([])
    apply_theme(app)
    from analysis.engine import analyze, Context
    from analysis.window import ReportWindow
    from analysis.workbook import export_report
    from analysis.files import analyze_file
    from analysis.offline_html import export_html
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        data = folder / "test.csv"
        data.write_text("TestTime,SN,V,Grade\n2026-12-31 19:00,00000001C,999,A:BIN 1# 5.601-5.620\n", encoding="utf-8")
        local = analyze_file(data, (480, 1200))
        assert {"分Bin分布", "班次码型", "数值复核"} <= {s.title for s in local.sections}
        export_html(local, folder / "report.html")
        export_report(local, folder / "report.xlsx")
        assert "connect-src 'none'" in (folder / "report.html").read_text(encoding="utf-8")

    demo = analyze("time", {"tables": [{"name": "Demo", "headers": ["Result"], "rows": [["OK"]]}]}, Context("Demo"))
    report = ReportWindow(demo)
    report.show()
    app.processEvents()
    if report.grab().isNull() or demo.sections[0].rows[0][2] != 1:
        raise RuntimeError("Analysis preview failed")
    report.close()
    for project in (False, True):
        window = AccessDialog(project=project)
        window.show()
        app.processEvents()
        if window.grab().isNull() or app.windowIcon().pixmap(48, 48).isNull():
            raise RuntimeError("Qt resource check failed")
        window.reject()
    from gui.messages import NoticeDialog
    for kind in ("information", "warning", "critical", "question"):
        text = "请至少勾选一张要查询的数据表。" if kind == "warning" else "核对结果\n" + "LongFilename_" * 50 + ".xlsx"
        notice = NoticeDialog(None, "提示", text, kind)
        notice.show()
        app.processEvents()
        if (notice.body.toPlainText() != text or notice.body.horizontalScrollBar().maximum()
                or notice.body.viewport().width() < 180):
            raise RuntimeError("Message layout failed: " + kind)
        notice.reject()
    print("Preflight OK: two projects, 102 tables, login, messages, analysis, ODBC and Excel imports.", flush=True)


def verify(binary):
    from PyInstaller.archive.readers import CArchiveReader
    package = CArchiveReader(str(binary))
    names = {name.replace("\\", "/"): name for name in package.toc}
    for item in ASSETS:
        if item not in names or package.extract(names[item]) != (ROOT / item).read_bytes():
            raise RuntimeError(f"Missing or changed resource: {item}")
    modules = package.open_embedded_archive("PYZ.pyz").toc
    for name in ("credentials", "gui.messages", "gui.access", "gui.main_window", "gui.projects",
                 "db.readonly", "db.connection", "core.registry", "core.time_query",
                 "core.multi_table", "core.multi_code", "core.bin_query", "core.custom_query",
                 "gui.offline", "analysis.fields", "analysis.files", "analysis.offline_html", "analysis.tasks",
                 "gui.insights", "analysis.engine", "analysis.window", "analysis.workbook",
                 "openpyxl", "xlsxwriter"):
        if name not in modules:
            raise RuntimeError(f"Missing module: {name}")
    if sys.platform == "win32":
        files = [p.split("/")[-1].lower() for p in names]
        for name in ("qwindows.dll", "qsvg.dll"):
            if name not in files:
                raise RuntimeError(f"Missing Qt plugin: {name}")
        if not any(f.startswith("pyodbc") and f.endswith(".pyd") for f in files):
            raise RuntimeError("Missing pyodbc extension")
    print(f"Bundle OK: {binary.name}, {binary.stat().st_size:,} bytes", flush=True)


def main():
    os.chdir(ROOT)
    if sys.argv[1:] == ["--check"]:
        preflight()
        return
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise SystemExit("Run this build on a Windows x64 runner.")
    subprocess.run([sys.executable, __file__, "--check"], check=True,
                   env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    args = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--onefile",
            "--windowed", "--noupx", "--name", "SqlAngel", "--icon", "data/ui/SqlAngel.ico",
            "--hidden-import", "pyodbc", "--hidden-import", "PySide6.QtSvg"]
    for name in ASSETS:
        args.extend(["--add-data", f"{name}:{Path(name).parent.as_posix()}"])
    subprocess.run([*args, "app.py"], check=True)
    verify(ROOT / "dist" / "SqlAngel.exe")


if __name__ == "__main__":
    main()
