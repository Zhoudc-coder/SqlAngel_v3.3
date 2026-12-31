"""五个页面共用的报告入口。分析线程不接收连接、查询任务或业务文件路径。"""

from datetime import datetime
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, Slot
from PySide6.QtWidgets import QCheckBox, QFileDialog

from analysis.tasks import LocalTask

from .components import button
from .messages import MessageBox


def time_sources(registry, mode, result):
    """从项目的本地映射得到字段所属工序。时间不跨工序、安装位借用。"""
    clocks, events = {}, {}
    if mode == "bin":
        for i, step in enumerate(registry.bin_steps(bool(result.get("key_only")))):
            fields = step["outputs"]
            times = [o["name"] for o in fields if o["db"].casefold() == "testtime"]
            for o in fields:
                if len(times) == 1:
                    clocks[o["name"]] = times[0]
                events[o["name"]] = "Bracket" if i == 0 else step["table"] + step.get("key_source", "")
    if mode == "multi":
        for h, kind, table, col in registry.columns:
            if kind == "ARM_BASE_M2590P316__Sn" and col in ("SNB", "SNC"):
                events[h] = "CA模组_" + col
            else:
                events[h] = "Bracket" if table in (None, registry.links.get("master")) else table
    return clocks, events


class ReportActions(QObject):
    def buttons(self, enabled):
        self.window.save.setEnabled(enabled)
        self.window.web.setEnabled(enabled)

    def show_report(self):
        if self.window is None:
            from analysis.window import ReportWindow

            self.window = ReportWindow(self.report, self.parent())
            self.window.requested.connect(self.save)
            self.window.web_requested.connect(self.html)
            self.buttons(self.writer is None)
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    @Slot()
    def save(self):
        self.save_format(False)

    @Slot()
    def html(self):
        self.save_format(True)

    def save_format(self, html):
        from analysis.files import local_path
        from analysis.offline_html import export_html
        from analysis.workbook import export_report

        ext = ".html" if html else ".xlsx"
        export = export_html if html else export_report

        if self.writer:
            return
        rep = self.report
        default = Path.home() / f"数据分析_{rep.title}_{datetime.now():%Y%m%d_%H%M%S}{ext}"
        name, _ = QFileDialog.getSaveFileName(
            self.window,
            "另存分析报告（请使用新文件名）",
            str(default),
            "HTML (*.html)" if html else "Excel (*.xlsx)",
            options=QFileDialog.DontConfirmOverwrite,
        )
        if not name or rep is not self.report:
            return
        if not name.lower().endswith(ext):
            name += ext
        try:
            local_path(name)
        except ValueError as exc:
            MessageBox.warning(self.window, "未保存", str(exc))
            return
        if Path(name).exists():
            MessageBox.warning(self.window, "未保存", "请使用新文件名，分析报告不会覆盖已有文件。")
            return
        self.writer = worker = LocalTask(export, rep, name)
        self.saving_report = rep
        self.buttons(False)
        worker.finished_ok.connect(self.saved)
        worker.failed.connect(self.save_error)
        self.owner._start_worker(worker)

    @Slot(object)
    def saved(self, path):
        self.writer = None
        previous, self.saving_report = self.saving_report, None
        self.log("已另存 " + path)
        if self.window:
            self.buttons(True)
            if self.report is not previous:
                return
            MessageBox.information(self.window, "分析报告已保存", path)

    @Slot(str)
    def save_error(self, text):
        self.writer = None
        previous, self.saving_report = self.saving_report, None
        self.log("未保存报告。" + text)
        if self.window:
            self.buttons(True)
            if self.report is not previous:
                return
            MessageBox.warning(self.window, "未保存报告", text)


class Insights(ReportActions):
    def __init__(self, owner, mode, head, project):
        super().__init__(owner.centralWidget())
        self.owner, self.mode, self.project = owner, mode, project
        self.job = self.report = self.window = self.writer = None
        self.enabled = QCheckBox("查询后分析")
        self.enabled.setToolTip(
            "仅本页生效。对本次全部返回行进行本地分析，无需额外连接。取消勾选会清除本页报告。"
        )
        self.action = button("开始分析", self.click, kind="headerAction")
        self.action.setMinimumWidth(99)
        self.action.hide()
        self.enabled.toggled.connect(self.toggle)
        head.addWidget(self.enabled)
        head.addWidget(self.action)

    def log(self, text):
        self.owner._log(getattr(self.owner, self.mode + "_log"), "数据分析 · " + text)

    def current(self):
        return getattr(self.owner, "_" + self.mode + "_result")

    def clear(self):
        if self.job:
            self.job.stop.set()
            self.job = None
        self.report = None
        if self.window:
            self.window.close()
            self.window.deleteLater()
            self.window = None
        self.action.setText("开始分析")
        self.action.setEnabled(False)

    @Slot(bool)
    def toggle(self, on):
        self.action.setVisible(on)
        self.clear()
        if on and self.current() is not None:
            self.ready(self.current())

    @Slot(object)
    def ready(self, result):
        if not self.enabled.isChecked() or result is not self.current() or self.job or self.report:
            return
        try:
            from analysis.engine import Context, analyze

            reg = self.owner.registry
            clocks, events = time_sources(reg, self.mode, result)
            ctx = Context(
                self.project,
                shifts=self.owner.shift_bounds,
                clocks=clocks,
                events=events,
                table=self.owner.custom_table_combo.currentText() if self.mode == "custom" else "",
                detect=reg.codes.detect if self.mode == "multi" else None,
                targets={h: k for h, k, _, _ in reg.columns} if self.mode == "multi" else {},
                keys=tuple(x["field"] for x in reg.key_selection()) if self.mode == "bin" else (),
                provisional=self.mode == "bin" and reg.provisional,
            )
            stop = Event()
            self.job = worker = LocalTask(analyze, self.mode, result, ctx, stop)
            worker.stop = stop
            worker.progress.connect(self.progress)
            worker.finished_ok.connect(self.done)
            worker.failed.connect(self.failed)
            self.action.setEnabled(True)
            self.action.setText("停止 · 0%")
            self.owner._start_worker(worker)
        except Exception as e:  # noqa: BLE001 - 隔离可选分析的错误
            self.error(str(e))

    @Slot(int, int, str)
    def progress(self, i, n, text):
        if self.sender() is self.job:
            self.action.setText(f"停止 · {i}%")

    @Slot(object)
    def done(self, report):
        if self.sender() is not self.job:
            return
        self.report = report
        self.job = None
        self.action.setText("查看分析")
        self.log("报告已就绪，点击「查看分析」。" + " ".join(report.alerts))

    @Slot(str)
    def failed(self, text):
        if self.sender() is self.job:
            self.error(text)

    def error(self, text):
        self.job = None
        self.action.setEnabled(True)
        self.action.setText("重试分析")
        self.log("未生成报告，原结果仍然可用。" + text)

    @Slot()
    def click(self):
        if self.job:
            self.clear()
            self.action.setEnabled(True)
            self.log("已停止，查询和导出不受影响。")
        elif self.report:
            try:
                self.show_report()
            except Exception as e:  # noqa: BLE001 - 隔离可选分析的错误
                self.log("报告窗口未打开。" + str(e))
        elif self.current() is not None:
            self.ready(self.current())
