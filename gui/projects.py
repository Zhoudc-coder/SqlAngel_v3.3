"""项目编辑器。修改在副本完成，确认前不写入，也不创建数据库客户端。"""

import json
from copy import deepcopy
from pathlib import Path
from PySide6.QtCore import Qt
from .messages import MessageBox
from PySide6.QtWidgets import (
    QDialog,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QLineEdit,
    QSpinBox,
    QWidget,
    QFileDialog,
    QAbstractItemView,
)
from config.projects import active, normalize, new_project
from core.codes import CodeRules, presets
from core.codes import M2590_ORDER
from core.multi_code import CA_ARM
from core.registry import Registry, EXCLUDED_FIELDS
from .components import box, button, label, combo
from .dialogs import heading


def grid(titles, n):
    table = QTableWidget(n, len(titles))
    table.setHorizontalHeaderLabels(titles)
    table.verticalHeader().setDefaultSectionSize(36 if n == 11 else 33)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.NoSelection)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    return table


class ProjectDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = deepcopy(cfg)
        self.project = active(self.cfg)
        self.registry = Registry(self.project)
        self.order = self.registry.codes.order
        self.setWindowTitle("SqlAngel · 项目配置")
        self.resize(970, 735)
        self.setStyleSheet("""
        QTabWidget::pane { background:white;border:1px solid #e3dbc9;border-radius:6px; }
        QTabBar::tab {padding:10px 24px;color:#716858;background:#eeeae2;border-top-left-radius:6px;border-top-right-radius:6px;margin-right:3px;}
        QTabBar::tab:selected {background:#f7ebcb;color:#59482e;font-weight:600;}
        QTableWidget QComboBox,QTableWidget QLineEdit,QTableWidget QSpinBox { min-height:23px;margin:2px 5px; }
        """)
        root = box(self, vertical=True, margin=18, space=12)
        head = heading("项目配置", "独立保存当前项目的识别规则、关键字段与表结构。")
        head.addWidget(label("项目名称", "muted"))
        self.name = QLineEdit(self.project["name"])
        self.name.setMaxLength(48)
        self.name.setFixedWidth(215)
        head.addWidget(self.name)
        root.addLayout(head)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        def page(title):
            p = QWidget()
            self.tabs.addTab(p, title)
            return box(p, vertical=True, margin=14, space=10)

        layout = page("码型规则")
        layout.addWidget(
            label(
                "位数为 0 时停用。明码可填多种位数，尾码留空表示不限。多个值用逗号分隔，字母不区分大小写。",
                "muted",
            )
        )
        self.rules = grid(["编码类别", "位数", "尾码", "字段映射"], len(self.order))
        header = self.rules.horizontalHeader()
        for i, width in [(1, 124), (3, 152)]:
            header.setSectionResizeMode(i, QHeaderView.Fixed)
            self.rules.setColumnWidth(i, width)
        layout.addWidget(self.rules, 1)
        for i, k in enumerate(self.order):
            self.rules.setItem(i, 0, QTableWidgetItem("  " + ("明码" if k == "SN48" else k)))
            tail = QLineEdit()
            if k == "SN48":
                spin = QLineEdit()
                spin.textChanged.connect(lambda t, e=tail: self._toggle_tail(t.strip() != "0", e))
            else:
                spin = QSpinBox()
                spin.setRange(0, 128)
                spin.setSpecialValueText("停用")
                spin.valueChanged.connect(lambda n, e=tail: self._toggle_tail(n, e))
            self.rules.setCellWidget(i, 1, spin)
            self.rules.setCellWidget(i, 2, tail)
        self._load_rules(self.project["rules"])
        tools = box()
        tools.addWidget(button("恢复本项目初始规则", self._reset_rules))
        tools.addStretch()
        self.sample = QLineEdit()
        self.sample.setPlaceholderText("输入一个码试识别")
        tools.addWidget(self.sample)
        tools.addWidget(button("识别", self._try_code, "search"))
        layout.addLayout(tools)

        layout = page("关键分Bin字段")
        self.key_tip = label("", "muted")
        layout.addWidget(self.key_tip)
        self.keys = grid(["关联码", "来源表", "字段名 · 按行号导出"], 12)
        for i, width in [(0, 158), (1, 245)]:
            self.keys.horizontalHeader().setSectionResizeMode(i, QHeaderView.Fixed)
            self.keys.setColumnWidth(i, width)
        layout.addWidget(self.keys, 1)
        layout.addWidget(button("恢复初始字段", lambda: self._fill_keys(True)), 0, Qt.AlignLeft)

        layout = page("表结构与关联")
        self.summary = label("", "panelTitle")
        layout.addWidget(self.summary)
        layout.addWidget(
            label(
                "导入本地 JSON 结构包，包含数据表、主关联、多码字段和完整分Bin步骤。导出不含连接或账号。",
                "muted",
            )
        )
        self.tables = grid(["数据表（dbo）", "字段数", "业务字段数"], 0)
        layout.addWidget(self.tables, 1)
        tools = box()
        tools.addWidget(button("导入结构包", self._import, "import"))
        self.export = button("导出结构包", self._export, "export")
        tools.addWidget(self.export)
        if self.project["id"] == "p2" and not self.registry.m2590:
            tools.addWidget(button("恢复 M2590 预设", self._restore_m2590))
        tools.addStretch()
        layout.addLayout(tools)
        self._refresh()
        footer = box()
        footer.addWidget(label("仅保存本地配置，连接地址请在「连接设置」中修改。", "muted"))
        footer.addStretch()
        footer.addWidget(button("取消", self.reject))
        footer.addWidget(button("保存配置", self._save, kind="primary"))
        root.addLayout(footer)

    @staticmethod
    def _toggle_tail(n, edit):
        if not n:
            edit.clear()
        edit.setEnabled(bool(n))
        edit.setPlaceholderText("不限尾码" if n else "—")

    def _load_rules(self, rules):
        for i, k in enumerate(self.order):
            n = rules[k]["length"]
            if k == "SN48":
                self.rules.cellWidget(i, 1).setText(str(n))
            else:
                self.rules.cellWidget(i, 1).setValue(n)
            e = self.rules.cellWidget(i, 2)
            self._toggle_tail(n, e)
            e.setText(rules[k]["suffix"])

    def _reset_rules(self):
        pid = self.project["id"]
        self._load_rules(presets("legacy_p2" if pid == "p2" and self.order != M2590_ORDER else pid))

    def read_rules(self):
        return CodeRules(
            {
                k: dict(
                    length=self.rules.cellWidget(i, 1).text()
                    if k == "SN48"
                    else self.rules.cellWidget(i, 1).value(),
                    suffix=self.rules.cellWidget(i, 2).text(),
                )
                for i, k in enumerate(self.order)
            }
        )

    def _try_code(self):
        try:
            kind = self.read_rules().detect(self.sample.text())
            MessageBox.information(
                self, "本地识别", ("明码" if kind == "SN48" else kind) or "未匹配当前规则"
            )
        except ValueError as exc:
            MessageBox.warning(self, "码型冲突", str(exc))

    def _refresh(self):
        reg = self.registry
        self.summary.setText(
            f"{len(reg.tables)} 张表   ·   主关联  {reg.links.get('master', '待配置')}   ·   完整分Bin {sum(len(s['outputs']) for s in reg.bin_mapping['steps'])} 列"
        )
        self.export.setEnabled(bool(reg.tables))
        self.tables.setRowCount(len(reg.tables))
        for i, t in enumerate(reg.tables):
            for j, v in enumerate((t["name"], len(t["fields"]), len(t["business_fields"]))):
                item = QTableWidgetItem("  " + str(v))
                item.setToolTip("、".join(t["fields"]))
                self.tables.setItem(i, j, item)
        for i, k in enumerate(self.order):
            status = QTableWidgetItem("已配置" if k in reg.inputs else "待配置")
            status.setTextAlignment(Qt.AlignCenter)
            if k in reg.inputs:
                t, cols = reg.inputs[k]
                status.setToolTip(t + " · " + "、".join(cols))
            if k == CA_ARM and k in reg.inputs:
                status.setToolTip("Table_CA模组绑码 · " + CA_ARM + "，按 SNB、SNC 两个滑块位置查询")
            self.rules.setItem(i, 3, status)
        self._fill_keys()

    def _fill_keys(self, reset=False):
        reg = self.registry
        selection = reg.default_keys if reset else reg.key_selection()
        self.key_tip.setText(
            "可选 12 个不同名称的字段。选表后核对关联码，按行号导出，全部留空则使用初始设置。"
            if reg.links
            else "请先在「表结构与关联」中导入含主关联的结构包。"
        )
        self.keys.setEnabled(bool(reg.links))
        indirect = {s["table"] for s in reg.bin_mapping["steps"] if s["key_type"] == "M"}
        for i in range(12):
            a = combo(["Bracket_SN", "CS_SN"])
            t = combo([""] + [v for v in reg.table_names() if v not in indirect])
            f = combo()

            def update(name, anchor=a, field=f):
                field.clear()
                field.addItem("")
                field.addItems(
                    [x for x in (reg.get_table(name) or {}).get("fields", []) if x not in EXCLUDED_FIELDS]
                )
                anchor.setCurrentIndex({"bracket": 0, "cs": 1}.get(reg.anchors.get(name), -1))
                anchor.setEnabled(bool(name) and name not in reg.anchors)

            t.currentTextChanged.connect(update)
            update("")
            if selection:
                entry = selection[i]
                t.setCurrentText(entry["table"])
                a.setCurrentIndex(int(entry["anchor"] == "cs"))
                f.setCurrentText(entry["field"])
            for j, w in enumerate([a, t, f]):
                self.keys.setCellWidget(i, j, w)

    def read_keys(self):
        rows = []
        for i in range(12):
            a, t, f = (self.keys.cellWidget(i, j) for j in range(3))
            if not t.currentText() and not f.currentText():
                continue
            if a.currentIndex() < 0 or not t.currentText() or not f.currentText():
                raise ValueError(f"请补全第 {i + 1} 项的关联码、表和字段")
            rows.append(
                dict(
                    table=t.currentText(),
                    field=f.currentText(),
                    anchor=["bracket", "cs"][a.currentIndex()],
                )
            )
        if rows == self.registry.default_keys:
            return None
        return rows or None

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入当前项目的表结构", "", "结构包 (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("需要 JSON 结构包")
            candidate = dict(self.project, mapping=data, key_fields=None)
            reg = Registry(candidate)
            if (
                MessageBox.question(
                    self,
                    "替换当前项目映射",
                    f"导入 {len(reg.tables)} 张表并清空原关键字段选择？保存配置后生效。",
                )
                != MessageBox.Yes
            ):
                return
            self.project.update(candidate)
            self.registry = reg
            self._refresh()
        except Exception as exc:
            MessageBox.warning(self, "未导入结构包", str(exc))

    def _restore_m2590(self):
        if (
            MessageBox.question(
                self,
                "恢复项目二",
                "将恢复 M2590 表结构、码型和关键字段，保留已保存的连接和名称。未保存的修改会丢弃。确定应用吗？",
            )
            != MessageBox.Yes
        ):
            return
        saved = active(self.parent().config)
        preset = new_project(saved["name"], "p2")
        preset["connection"] = deepcopy(saved["connection"])
        if not preset["connection"]["database"]:
            preset["connection"]["database"] = "M2590"
        self.project.update(preset)
        self.cfg = normalize(self.cfg)
        self.accept()

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出表结构", "SqlAngel_mapping.json", "结构包 (*.json)"
        )
        if path:
            try:
                if Path(path).resolve() == self.parent().config_path.resolve():
                    raise ValueError("不能覆盖连接配置")
                Path(path).write_text(
                    json.dumps(self.registry.mapping, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except Exception as exc:
                MessageBox.warning(self, "导出失败", str(exc))

    def result_config(self):
        return self.cfg

    def _save(self):
        try:
            self.project.update(
                name=self.name.text().strip(), rules=self.read_rules().rules, key_fields=self.read_keys()
            )
            cfg = normalize(self.cfg)
            Registry(active(cfg))
        except Exception as exc:
            MessageBox.warning(self, "请核对项目配置", str(exc))
            return
        self.cfg = cfg
        self.accept()
