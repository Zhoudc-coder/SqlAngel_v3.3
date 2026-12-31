"""登录与项目配置验证。窗口只做本地校验，不创建任何数据库连接。"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QFrame, QLineEdit
from credentials import authenticate
from .components import box, label, button, style
from .art import LOGO, picture, icon


class AccessDialog(QDialog):
    def __init__(self, parent=None, *, project=False):
        super().__init__(parent)
        self.project = project
        self.verified = False
        self.failures = 0
        self.setWindowTitle("SqlAngel · " + ("项目配置验证" if project else "登录"))
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setModal(True)
        self.setFixedWidth(408)
        self.setStyleSheet("""
        QDialog {background:#faf8f2;}
        QFrame#accessPanel {background:#fffefd; border:1px solid #dfd6c4;border-radius:15px;}
        QLabel#credit {font-size:12px;color:#83745b;}
        QLabel#alert {font-size:12px;color:#994828;}
        QLineEdit {min-height:38px;}
        """)
        root = box(self, vertical=True, margin=(19, 19, 19, 15), space=13)
        card = style(QFrame(), "accessPanel")
        root.addWidget(card)
        body = box(card, vertical=True, margin=(27, 21, 27, 25), space=8)
        body.addWidget(picture(LOGO, 55, 55), 0, Qt.AlignHCenter)
        body.addWidget(label("项目配置验证" if project else "SqlAngel", "brand"), 0, Qt.AlignHCenter)
        body.addWidget(
            label("验证通过后可编辑当前项目" if project else "登录生产数据查询工作台", "muted"),
            0,
            Qt.AlignHCenter,
        )
        body.addSpacing(10)
        if not project:
            self.username = QLineEdit()
            self.username.setPlaceholderText("请输入用户名")
            self.username.setAccessibleName("用户名")
            self.username.setMaxLength(64)
            body.addWidget(label("用户名"))
            body.addWidget(self.username)
            body.addSpacing(6)
        title = "项目配置密码" if project else "密码"
        body.addWidget(label(title))
        self.password = QLineEdit()
        self.password.setAccessibleName(title)
        self.password.setPlaceholderText("请输入" + title)
        self.password.setEchoMode(QLineEdit.Password)
        self.password.addAction(icon("key"), QLineEdit.LeadingPosition)
        body.addWidget(self.password)
        self.message = label("", "alert")
        self.message.setMinimumHeight(18)
        body.addWidget(self.message)
        actions = box(space=10)
        actions.addWidget(button("取消" if project else "退出", self.reject), 1)
        self.submit = button("验证" if project else "登录", self.accept, kind="primary")
        self.submit.setDefault(True)
        actions.addWidget(self.submit, 2)
        body.addLayout(actions)
        if not project:
            root.addWidget(label("Proudly presented by Decheng", "credit"), 0, Qt.AlignHCenter)
        self.cooldown = QTimer(self)
        self.cooldown.setSingleShot(True)
        self.cooldown.timeout.connect(self._retry)
        self.setFixedHeight(self.sizeHint().height())
        (self.password if project else self.username).setFocus()

    def _retry(self):
        self.submit.setEnabled(True)
        self.message.clear()
        self.password.setFocus()

    def accept(self):
        if not self.submit.isEnabled():
            return
        if not self.project and not self.username.text().strip():
            self.message.setText("请输入用户名。")
            self.username.setFocus()
            return
        if not self.password.text():
            self.message.setText("请输入密码。")
            self.password.setFocus()
            return
        if len(self.password.text().encode("utf-16-le")) > 512:
            self.password.clear()
            self.message.setText("密码过长，请重新输入。")
            return
        self.submit.setEnabled(False)
        try:
            ok = authenticate(
                self.password.text(), username=None if self.project else self.username.text().strip()
            )
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            self.message.setText("无法读取验证配置，请联系维护人员。")
            return
        finally:
            self.password.clear()
        if ok:
            self.verified = True
            super().accept()
            return
        self.failures += 1
        if self.failures >= 5:
            self.message.setText("验证失败，请等待 10 秒后再试。")
            self.cooldown.start(10000)
        else:
            self._retry()
            self.message.setText("项目配置密码错误。" if self.project else "用户名或密码错误。")

    def reject(self):
        self.password.clear()
        self.verified = False
        super().reject()


def authorize(parent=None, *, project=False):
    dialog = AccessDialog(parent, project=project)
    try:
        return dialog.exec() == QDialog.Accepted and dialog.verified
    finally:
        dialog.deleteLater()
