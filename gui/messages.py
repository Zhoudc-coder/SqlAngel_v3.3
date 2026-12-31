"""共用消息窗口。正文按可用宽度排版，长内容可滚动、选择和复制。"""

from math import ceil

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextOption, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QMessageBox,
    QSizePolicy,
    QStyle,
    QTextEdit,
)

from .components import box, button, label


class NoticeDialog(QDialog):
    def __init__(self, parent, title, text, kind):
        super().__init__(parent)
        self.setWindowTitle("SqlAngel · " + title)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setModal(True)
        root = box(self, vertical=True, margin=(22, 19, 22, 18), space=12)
        head = box(space=10)
        symbol = QLabel()
        standard = {
            "information": QStyle.SP_MessageBoxInformation,
            "warning": QStyle.SP_MessageBoxWarning,
            "critical": QStyle.SP_MessageBoxCritical,
            "question": QStyle.SP_MessageBoxQuestion,
        }[kind]
        symbol.setPixmap(self.style().standardIcon(standard).pixmap(26, 26))
        head.addWidget(symbol)
        self.heading = label(title, "panelTitle")
        self.heading.setTextFormat(Qt.PlainText)
        self.heading.setWordWrap(True)
        head.addWidget(self.heading, 1)
        root.addLayout(head)

        self.body = QTextEdit()
        self.body.setAccessibleName(title)
        self.body.setReadOnly(True)
        self.body.setAcceptRichText(False)
        self.body.setStyleSheet("QTextEdit {background: transparent; border: none; padding: 0;}")
        self.body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.body.setMinimumHeight(32)
        self.body.document().setDocumentMargin(2)
        self.body.setLineWrapMode(QTextEdit.WidgetWidth)
        self.body.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.body.setTabChangesFocus(True)
        self.body.setPlainText(str(text))
        root.addWidget(self.body, 1)

        actions = box(space=10)
        self.copy = button("复制全文", self.copy_text, "copy", "link")
        actions.addWidget(self.copy)
        actions.addStretch(1)
        self.confirm = button(
            "是" if kind == "question" else "确定",
            self.accept,
            kind="secondary" if kind == "question" else "primary",
        )
        self.confirm.setMinimumWidth(78)
        self.cancel = None
        if kind == "question":
            self.cancel = button("否", self.reject, kind="primary")
            self.cancel.setMinimumWidth(78)
            actions.addWidget(self.cancel)
        actions.addWidget(self.confirm)
        root.addLayout(actions)
        default = self.cancel if self.cancel is not None else self.confirm
        default.setDefault(True)
        default.setFocus()
        self._fit(parent)

    def copy_text(self):
        QApplication.clipboard().setText(self.body.toPlainText())
        self.copy.setText("已复制")

    def _fit(self, parent):
        # 使用当前屏幕的逻辑像素。用相同字体和换行规则测量正文，不限制窗口后续缩放。
        self.ensurePolished()
        screen = (parent.screen() if parent else self.screen()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        max_width = max(280, min(760, area.width() - 48))
        max_height = max(180, min(640, area.height() - 90))
        doc = QTextDocument()
        doc.setDefaultFont(self.body.font())
        doc.setDefaultTextOption(self.body.document().defaultTextOption())
        doc.setDocumentMargin(self.body.document().documentMargin())
        doc.setPlainText(self.body.toPlainText())
        doc.setTextWidth(max_width - 56)
        width = min(max_width, max(390, ceil(doc.idealWidth()) + 60))
        doc.setTextWidth(width - 52)
        # 由布局推导标题、按钮、边距和间距占用的高度。
        self.resize(width, max_height)
        self.layout().activate()
        chrome = self.height() - self.body.height()
        height = chrome + max(38, ceil(doc.size().height()) + 8)
        self.resize(width, min(max_height, height))


class MessageBox:
    """为应用中的四种提示复用同一窗口，保留原确认返回值。"""

    Yes = QMessageBox.Yes
    No = QMessageBox.No

    @staticmethod
    def _show(parent, title, text, kind):
        dialog = NoticeDialog(parent, title, text, kind)
        try:
            result = dialog.exec()
            if kind == "question":
                return QMessageBox.Yes if result == QDialog.Accepted else QMessageBox.No
            return QMessageBox.Ok
        finally:
            dialog.deleteLater()

    @classmethod
    def information(cls, parent, title, text):
        return cls._show(parent, title, text, "information")

    @classmethod
    def warning(cls, parent, title, text):
        return cls._show(parent, title, text, "warning")

    @classmethod
    def critical(cls, parent, title, text):
        return cls._show(parent, title, text, "critical")

    @classmethod
    def question(cls, parent, title, text):
        return cls._show(parent, title, text, "question")
