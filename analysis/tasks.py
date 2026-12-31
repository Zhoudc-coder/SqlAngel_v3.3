"""本地任务，线程中没有数据库连接或查询执行入口。"""

from PySide6.QtCore import QThread, Signal


class LocalTask(QThread):
    progress = Signal(int, int, str)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn = fn
        self.args = args

    def run(self):
        try:
            self.finished_ok.emit(self.fn(*self.args, progress=self.progress.emit))
        except Exception as exc:  # noqa: BLE001 - 任务与主窗口隔离
            self.failed.emit(str(exc) or type(exc).__name__)
