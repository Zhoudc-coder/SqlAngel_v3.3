"""独立的文件分析入口。可在未配置数据源的情况下使用。"""

from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QTime, Slot
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QTimeEdit

from analysis.tasks import LocalTask

from .components import box, button, label
from .insights import ReportActions
from .messages import MessageBox


class Offline(ReportActions):
    def __init__(self, owner):
        super().__init__(owner.centralWidget())
        self.owner = owner
        self.job = self.window = self.report = self.writer = None
        self.entry = button(
            "离线分析 · 班次",
            self.open,
            kind="headerAction",
            tip="读取本地数据文件，或调整当前项目的分析班次",
        )
        self.dlg = QDialog(self.parent())
        self.dlg.setWindowTitle("SqlAngel · 离线分析")
        self.dlg.setMinimumWidth(470)
        body = box(self.dlg, vertical=True, margin=22, space=14)
        body.addWidget(label("本地文件分析", "title"))
        for msg in (
            "无需连接数据库。请选择本机 CSV 或 XLSX 数据文件。",
            "首行为字段名，读取可见工作表，保留重复行。",
        ):
            body.addWidget(label(msg, "muted"))
        row = box()
        row.addWidget(label("CSV 编码"))
        self.encoding = QComboBox()
        self.encoding.addItems(["UTF-8", "GB18030"])
        row.addWidget(self.encoding)
        row.addStretch()
        self.nulls = QCheckBox("文本 NULL 视为空白")
        self.nulls.setChecked(True)
        row.addWidget(self.nulls)
        body.addLayout(row)
        body.addWidget(label("班次设置", "panelTitle"))
        row = box()
        self.day = QTimeEdit(QTime(8, 0))
        self.night = QTimeEdit(QTime(20, 0))
        for name, w in (("白班开始", self.day), ("夜班开始", self.night)):
            row.addWidget(label(name))
            w.setDisplayFormat("HH:mm")
            w.setMinimumWidth(98)
            w.setButtonSymbols(QTimeEdit.NoButtons)
            row.addWidget(w)
        body.addLayout(row)
        body.addWidget(label("适用于本次会话新生成的报告。夜班跨日，按开班日归属。", "muted"))
        self.status = label("未选择文件", "muted")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setMaximumWidth(470)
        body.addWidget(self.status)
        actions = box()
        self.apply = button("应用班次", self.apply_bounds)
        self.view = button("查看报告", self.view_report)
        self.view.setEnabled(False)
        self.start = button("选择文件分析", self.run, kind="primary")
        for w in (self.apply, self.view, self.start):
            actions.addWidget(w)
        body.addLayout(actions)

    def log(self, text):
        self.status.setText(text)

    @Slot()
    def open(self):
        self.dlg.showNormal()
        self.dlg.raise_()
        self.dlg.activateWindow()

    @Slot()
    def view_report(self):
        self.dlg.hide()
        self.show_report()

    @Slot()
    def apply_bounds(self):
        a, b = (w.time().hour() * 60 + w.time().minute() for w in (self.day, self.night))
        if a >= b:
            MessageBox.warning(self.dlg, "请检查班次", "白班开始时间应早于夜班开始时间。")
            return False
        self.owner.shift_bounds = (a, b)
        self.log("已应用于后续分析。已有报告保留原班次，重新勾选查询后分析即可重算。")
        return True

    @Slot()
    def run(self):
        if self.job:
            self.job.stop.set()
            self.start.setEnabled(False)
            self.log("正在停止…")
            return
        if not self.apply_bounds():
            return
        path, _ = QFileDialog.getOpenFileName(
            self.dlg, "请选择本机数据文件", str(Path.home()), "本地数据 (*.csv *.xlsx)"
        )
        if not path:
            return
        from analysis.files import analyze_file

        if self.window:
            self.window.close()
            self.window.deleteLater()
            self.window = None
        self.report = None
        self.view.setEnabled(False)
        self.apply.setEnabled(False)
        self.start.setText("停止分析")
        self.log("正在读取 " + Path(path).name)
        stop = Event()
        enc = ("utf-8-sig", "gb18030")[self.encoding.currentIndex()]
        self.job = w = LocalTask(
            analyze_file, path, self.owner.shift_bounds, stop, enc, self.nulls.isChecked()
        )
        w.stop = stop
        w.progress.connect(self.update_progress)
        w.finished_ok.connect(self.complete)
        w.failed.connect(self.failed)
        self.owner._start_worker(w)

    @Slot(int, int, str)
    def update_progress(self, n, total, s):
        self.log(f"{s} · 已分析 {n:,} 行")

    def reset(self):
        stopped = self.job.stop.is_set()
        self.job = None
        self.apply.setEnabled(True)
        self.start.setEnabled(True)
        self.start.setText("选择文件分析")
        if stopped:
            self.log("本次分析已停止。")
        return stopped

    @Slot(object)
    def complete(self, rep):
        if self.reset():
            return
        self.report = rep
        self.view.setEnabled(True)
        self.log("分析完成 · " + rep.project)
        if self.dlg.isVisible():
            self.view_report()

    @Slot(str)
    def failed(self, msg):
        if not self.reset():
            self.log("未生成报告。" + msg)
            if self.dlg.isVisible():
                MessageBox.warning(self.dlg, "离线分析未完成", msg)
