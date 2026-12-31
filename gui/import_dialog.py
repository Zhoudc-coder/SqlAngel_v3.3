from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
)

from core import intake
from .dialogs import heading
from .components import box, field, style, combo
from PySide6.QtWidgets import QFrame


class ImportDialog(QDialog):
    def __init__(self, parent, samples, mode, aliases):
        super().__init__(parent)
        self.setWindowTitle("SqlAngel · 导入查找列")
        self.resize(878, 526)
        self.samples, self.mode, self.aliases = samples, mode, aliases
        layout = box(self, vertical=True, margin=20, space=14)
        layout.addLayout(heading("导入查找列", "点击预览中的任意列，或用下拉框选择要导入的列。"))
        row = box(space=16)
        self.sheets = combo([s.name or "CSV" for s in samples])
        self.header = QCheckBox("首个非空行是标题")
        self.columns = combo()
        row.addLayout(field("工作表", self.sheets), 2)
        row.addLayout(field("查找列", self.columns), 4)
        row.addWidget(self.header)
        layout.addLayout(row)
        card = style(QFrame(), "panel")
        panel = box(card, vertical=True, margin=8)
        layout.addWidget(card, 1)
        self.grid = QTableWidget()
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.setSelectionBehavior(QAbstractItemView.SelectColumns)
        self.grid.setSelectionMode(QAbstractItemView.SingleSelection)
        self.grid.horizontalHeader().setDefaultSectionSize(175)
        self.grid.setAlternatingRowColors(True)
        self.grid.verticalHeader().setDefaultSectionSize(33)
        panel.addWidget(self.grid)
        self.info = style(QLabel(), "muted")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        self.buttons.button(QDialogButtonBox.Ok).setText("导入选中列")
        self.buttons.button(QDialogButtonBox.Cancel).setText("取消")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.sheets.setCurrentIndex(next(i for i, s in enumerate(samples) if s.rows))
        self.sheets.currentIndexChanged.connect(self.switch)
        self.header.toggled.connect(self.refresh)
        self.columns.currentIndexChanged.connect(self.select)
        self.grid.cellClicked.connect(lambda r, c: self.columns.setCurrentIndex(c))
        self.grid.horizontalHeader().sectionClicked.connect(self.columns.setCurrentIndex)
        self.switch()

    def switch(self):
        self.sample = self.samples[self.sheets.currentIndex()]
        header, col = intake.suggest(
            self.sample,
            self.aliases,
            self.mode,
            getattr(getattr(self.parent(), "registry", None), "codes", None),
        )
        self.header.blockSignals(True)
        self.header.setChecked(header)
        self.header.blockSignals(False)
        self.refresh()
        self.columns.setCurrentIndex(col)

    def refresh(self):
        headers = self.sample.headers(self.header.isChecked())
        old = self.columns.currentIndex()
        self.grid.clearContents()
        self.grid.setRowCount(len(self.sample.rows))
        self.grid.setColumnCount(len(headers))
        labels = [f"第{i + 1}列  {h[:70]}" for i, h in enumerate(headers)]
        self.grid.setHorizontalHeaderLabels(labels)
        for i, row in enumerate(self.sample.rows):
            self.grid.setVerticalHeaderItem(
                i,
                QTableWidgetItem(
                    ("标题 " if i == 0 and self.header.isChecked() else "") + str(self.sample.start + i)
                ),
            )
            for j in range(len(headers)):
                self.grid.setItem(
                    i,
                    j,
                    QTableWidgetItem(str(row[j])[:150] if j < len(row) and row[j] is not None else ""),
                )
        self.columns.clear()
        self.columns.addItems(labels)
        self.columns.setCurrentIndex(max(0, old) if old < len(labels) else 0)
        self.select()

    def select(self):
        col = self.columns.currentIndex()
        if col >= 0:
            self.grid.selectColumn(col)
        valid = col >= 0 and len(self.sample.rows) > int(self.header.isChecked())
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(valid)
        self.info.setText(
            (
                "预览最多 8 行。核对标题和所选列，重复标题按列号区分。"
                + ("多表查找固定匹配 SN，不会自动换码。" if self.mode == "mt" else "")
                + "公式按缓存值读取，无缓存及疑似失真的长数字将列入异常。"
            )
            if valid
            else "当前工作表没有可导入的数据行，请核对标题或更换工作表。"
        )
