"""SqlAngel 对话框的标题与当前项目字段核对清单。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QFrame,
)
from .components import box, label, button, style
from .art import LOGO, picture


def heading(title, subtitle):
    h = box(space=12)
    h.addWidget(picture(LOGO, 43, 43))
    copy = box(vertical=True, space=1)
    copy.addWidget(label(title, "panelTitle"))
    copy.addWidget(label(subtitle, "muted"))
    h.addLayout(copy)
    h.addStretch(1)
    return h


def key_fields(parent, registry):
    registry.bin_steps(True)
    dialog = QDialog(parent)
    dialog.setWindowTitle("SqlAngel · 关键分Bin字段")
    dialog.resize(743, 636)
    root = box(dialog, vertical=True, margin=20, space=16)
    root.addLayout(
        heading(
            "关键分Bin信息",
            "第 7–10 项暂按 12 月列名读取，旧位置可用完整模式核对。"
            if registry.provisional
            else "下表按导出顺序排列，不包含可选的查询码。",
        )
    )
    card = style(QFrame(), "panel")
    layout = box(card, vertical=True, margin=9)
    grid = QTableWidget(0, 2)
    grid.setHorizontalHeaderLabels(["字段名", "来源表"])
    grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
    grid.setSelectionBehavior(QAbstractItemView.SelectRows)
    grid.setAlternatingRowColors(True)
    grid.verticalHeader().setDefaultSectionSize(35)
    grid.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
    grid.setColumnWidth(1, 202)
    for field in registry.key_selection():
        n = grid.rowCount()
        grid.insertRow(n)
        grid.setItem(n, 0, QTableWidgetItem(field["field"]))
        grid.setItem(n, 1, QTableWidgetItem(field["table"]))
    layout.addWidget(grid)
    root.addWidget(card, 1)
    root.addWidget(button("关闭", dialog.accept, kind="primary"), 0, Qt.AlignRight)
    dialog.exec()
