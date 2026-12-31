# -*- coding: utf-8 -*-
"""设置对话框：配置 SQL Server 连接（写入 config.json）。"""

from __future__ import annotations

import copy
from config.projects import active

from PySide6.QtCore import Slot
from .messages import MessageBox
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLineEdit,
    QSpinBox,
)

from config.defaults import COMMON_DRIVERS

from .components import box, label, button, style, field, rule, combo
from .dialogs import heading
from .workers import Worker, make_test_task


class SettingsDialog(QDialog):
    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("SqlAngel · 连接设置")
        self.resize(660, 610)
        self._cfg = copy.deepcopy(config)
        self._worker: Worker | None = None
        self._build_ui()
        self._load_to_ui()
        for control in (self.driver, self.server, self.database, self.username, self.password):
            control.currentTextChanged.connect(
                self.test_label.clear
            ) if control is self.driver else control.textChanged.connect(self.test_label.clear)
        for control in (self.timeout, self.port):
            control.valueChanged.connect(self.test_label.clear)
        for control in (self.trusted, self.encrypt, self.trust_cert):
            control.toggled.connect(self.test_label.clear)

    # ---- UI ----
    def _build_ui(self) -> None:
        root = box(self, vertical=True, margin=21, space=14)
        name = active(self._cfg)["name"] if "projects" in self._cfg else "项目一"
        root.addLayout(heading("连接设置 · " + name, "仅用于当前项目。测试连接只访问下方填写的目标库。"))
        card = style(QFrame(), "panel")
        body = box(card, vertical=True, margin=18, space=11)
        root.addWidget(card, 1)
        self.driver = combo(COMMON_DRIVERS)
        self.driver.setEditable(True)
        self.detect_btn = button("检测驱动", self._on_detect_drivers, "search")
        drivers = box()
        drivers.addWidget(self.driver, 1)
        drivers.addWidget(self.detect_btn)
        body.addWidget(label("ODBC 驱动"))
        body.addLayout(drivers)
        self.server = QLineEdit()
        self.server.setPlaceholderText("主机名或 IP 地址")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.database = QLineEdit()
        self.timeout = QSpinBox()
        self.timeout.setSuffix(" 秒")
        self.timeout.setRange(1, 300)
        for title, w, title2, w2 in [
            ("服务器", self.server, "端口", self.port),
            ("数据库", self.database, "连接超时", self.timeout),
        ]:
            pair = box(space=16)
            pair.addLayout(field(title, w), 3)
            pair.addLayout(field(title2, w2), 1)
            body.addLayout(pair)
        body.addWidget(rule())
        self.trusted = QCheckBox("使用 Windows 集成认证")
        body.addWidget(self.trusted)
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        auth = box(space=16)
        auth.addLayout(field("用户名", self.username), 1)
        auth.addLayout(field("密码", self.password), 1)
        body.addLayout(auth)
        self.trusted.toggled.connect(self.username.setDisabled)
        self.trusted.toggled.connect(self.password.setDisabled)
        self.encrypt = QCheckBox("加密连接")
        self.trust_cert = QCheckBox("信任服务器证书")
        opts = box(space=20)
        opts.addWidget(self.encrypt)
        opts.addWidget(self.trust_cert)
        opts.addStretch()
        body.addLayout(opts)
        row = box()
        self.test_btn = button("测试连接", self._on_test, "db")
        self.test_label = label("", "muted")
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText("保存设置")
        self.buttons.button(QDialogButtonBox.Save).setObjectName("primary")
        self.buttons.button(QDialogButtonBox.Cancel).setText("取消")
        self.buttons.accepted.connect(self._on_save)
        self.buttons.rejected.connect(self.reject)
        row.addWidget(self.test_btn)
        row.addWidget(self.test_label, 1)
        row.addWidget(self.buttons)
        root.addLayout(row)
        self.form = card

    def _load_to_ui(self) -> None:
        c = self._cfg["connection"]
        self.driver.setCurrentText(str(c.get("driver", "")))
        self.server.setText(str(c.get("server", "")))
        self.port.setValue(int(c.get("port", 1433)))
        self.database.setText(str(c.get("database", "")))
        self.username.setText(str(c.get("username", "")))
        self.password.setText(str(c.get("password", "")))
        self.timeout.setValue(int(c.get("connect_timeout", 15)))
        self.trusted.setChecked(bool(c.get("trusted_connection", False)))
        self.encrypt.setChecked(bool(c.get("encrypt", False)))
        self.trust_cert.setChecked(bool(c.get("trust_server_certificate", True)))

    def _collect(self) -> dict:
        c = self._cfg["connection"]
        c["driver"] = self.driver.currentText().strip()
        c["server"] = self.server.text().strip()
        c["port"] = self.port.value()
        c["database"] = self.database.text().strip()
        c["username"] = self.username.text().strip()
        c["password"] = self.password.text()
        c["connect_timeout"] = self.timeout.value()
        c["trusted_connection"] = self.trusted.isChecked()
        c["encrypt"] = self.encrypt.isChecked()
        c["trust_server_certificate"] = self.trust_cert.isChecked()
        return self._cfg

    # ---- slots ----
    def _on_save(self) -> None:
        cfg = self._collect()
        if not cfg["connection"]["server"]:
            MessageBox.warning(self, "提示", "请填写服务器 IP。")
            return
        if not cfg["connection"]["database"]:
            MessageBox.warning(self, "提示", "请填写数据库名。")
            return
        self._result_config = cfg
        self.accept()

    def _on_test(self) -> None:
        if self._worker is not None:
            return
        cfg = self._collect()
        if not cfg["connection"]["server"] or not cfg["connection"]["database"]:
            MessageBox.warning(self, "连接信息不完整", "请先填写当前项目的服务器与数据库名。")
            return
        self.form.setEnabled(False)
        self.test_btn.setEnabled(False)
        self.test_label.setText("正在连接……")
        self.test_label.setStyleSheet("color: #786a4d;")
        self.buttons.setEnabled(False)
        self._worker = Worker(make_test_task(dict(cfg["connection"])))
        self._worker.finished_ok.connect(self._on_test_done)
        self._worker.failed.connect(self._on_test_failed)
        self._worker.finished.connect(self._on_test_finished)
        self._worker.start()

    @Slot()
    def _on_test_finished(self) -> None:
        worker = self._worker
        self._worker = None
        worker.deleteLater()
        self.buttons.setEnabled(True)
        self.form.setEnabled(True)
        self.test_btn.setEnabled(True)
        if self.trusted.isChecked():
            self.username.setEnabled(False)
            self.password.setEnabled(False)

    def _on_detect_drivers(self) -> None:
        from db.connection import DbError, list_odbc_drivers

        try:
            drivers = list_odbc_drivers()
        except DbError as exc:
            MessageBox.warning(self, "检测失败", str(exc))
            return
        if not drivers:
            MessageBox.warning(
                self,
                "检测结果",
                "未检测到任何 ODBC 驱动。\n请在目标电脑安装“ODBC Driver 17/18 for SQL Server”。",
            )
            return
        current = self.driver.currentText().strip()
        self.driver.clear()
        self.driver.addItems(drivers)
        if current and current in drivers:
            self.driver.setCurrentText(current)
        else:
            for pref in ("ODBC Driver 18", "ODBC Driver 17", "ODBC Driver 13"):
                match = next((d for d in drivers if d.startswith(pref)), None)
                if match:
                    self.driver.setCurrentText(match)
                    break
        MessageBox.information(
            self, "检测完成", f"检测到 {len(drivers)} 个驱动：\n" + "\n".join(drivers)
        )

    @Slot(object)
    def _on_test_done(self, result) -> None:
        ok, msg = result
        if ok:
            self.test_label.setText("连接成功")
            self.test_label.setStyleSheet("color: #47723a;")
        else:
            self.test_label.setText("连接失败")
            self.test_label.setStyleSheet("color: #ad3e28;")
            MessageBox.critical(self, "连接失败", msg)

    @Slot(str)
    def _on_test_failed(self, msg: str) -> None:
        self.test_label.setText("连接失败")
        self.test_label.setStyleSheet("color: #ad3e28;")
        MessageBox.critical(self, "连接失败", msg)

    def result_config(self) -> dict:
        return getattr(self, "_result_config", self._cfg)

    def done(self, result: int) -> None:
        if self._worker is None:
            super().done(result)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._worker is not None:
            event.ignore()
            return
        super().closeEvent(event)
