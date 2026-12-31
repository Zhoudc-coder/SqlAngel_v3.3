"""查询工作台共享控件。只读取预览和任务元数据，不访问数据库。"""

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QWidget,
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QComboBox,
    QStackedWidget,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QButtonGroup,
    QSizePolicy,
    QApplication,
    QAbstractItemView,
    QCompleter,
)
from PySide6.QtGui import QKeySequence, QShortcut
from .art import icon
from .preview import Preview

GOLD = "#92713c"


def style(w, name):
    w.setObjectName(name)
    return w


def label(text, name="label"):
    return style(QLabel(text), name)


def box(parent=None, *, vertical=False, margin=0, space=10):
    lay = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    lay.setSpacing(space)
    lay.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
    return lay


def rule(name="rule"):
    w = style(QFrame(), name)
    w.setFixedHeight(1)
    return w


def glyph(name, color=GOLD, size=19):
    w = QLabel()
    w.setPixmap(icon(name, color, size).pixmap(QSize(size, size), 2.0))
    w.setFixedSize(size, size)
    return w


def button(text, fn=None, symbol=None, kind="secondary", tip=""):
    b = style(QPushButton(text), kind)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    if symbol:
        color = {"primary": "#63502f", "link": GOLD, "nav": "#a18c6c"}.get(kind, "#8b7c63")
        size = 19 if kind == "nav" else 16
        b.setIcon(icon(symbol, color, size))
        b.setIconSize(QSize(size, size))
    if fn is not None:
        b.clicked.connect(fn)
    if tip:
        b.setToolTip(tip)
        if not text:
            b.setAccessibleName(tip)
    return b


def combo(items=(), width=None):
    w = QComboBox()
    w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(3)
    w.addItems(list(items))
    if width:
        w.setFixedWidth(width)
    w.currentTextChanged.connect(w.setToolTip)
    w.setToolTip(w.currentText())
    return w


def search(prompt):
    w = QLineEdit()
    w.addAction(icon("search", "#a8987e", 16), QLineEdit.LeadingPosition)
    w.setClearButtonEnabled(True)
    w.setPlaceholderText(prompt)
    return w


def panel_header(layout, *, tabs=False):
    """各分区使用相同的标题带，工具始终放在对应分区内。"""
    bar = style(QFrame(), "sectionHeader")
    bar.setMinimumHeight(50)
    bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    margin = (10, 0, 12, 0) if tabs else (17, 6, 15, 6)
    row = box(bar, margin=margin, space=8)
    layout.addWidget(bar)
    return row


def panel(title, symbol):
    w = style(QFrame(), "panel")
    outer = box(w, vertical=True, margin=0, space=0)
    head = panel_header(outer)
    head.addWidget(glyph(symbol))
    head.addWidget(label(title, "panelTitle"))
    head.addStretch()
    lay = box(vertical=True, margin=(17, 11, 17, 13), space=10)
    outer.addLayout(lay, 1)
    return w, lay, head


def field(title, w):
    layout = box(vertical=True, space=6)
    layout.addWidget(label(title))
    layout.addWidget(w)
    return layout


class Choices(QListWidget):
    """整行可点击，键盘空格沿用 Qt 内建勾选。"""

    def __init__(self):
        super().__init__()
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(70)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setIconSize(QSize(16, 16))
        self._pressed = None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            item = self.itemAt(event.position().toPoint())
            self._pressed = item
            if item is not None:
                self.setCurrentItem(item)
                self.setFocus()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed is not None:
            item = self._pressed
            self._pressed = None
            if self.itemAt(event.position().toPoint()) is item:
                item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        self._pressed = None
        event.accept()

    def bulk(self, state, only_visible=False):
        if not self.isEnabled():
            return
        for i in range(self.count()):
            item = self.item(i)
            if not only_visible or not item.isHidden():
                item.setCheckState(Qt.Checked if state else Qt.Unchecked)

    def bind_count(self, badge):
        def update():
            n = sum(self.item(i).checkState() == Qt.Checked for i in range(self.count()))
            badge.setText(f"已选 {n} / {self.count()}")

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(update)
        for signal in (self.itemChanged, self.model().rowsInserted, self.model().modelReset):
            signal.connect(lambda *_: timer.start(0))
        update()


class Results(QFrame):
    def __init__(self, owner, mode, form):
        super().__init__()
        self.setObjectName("panel")
        self.owner, self.mode, self.form = owner, mode, form
        self.setMinimumHeight(246)
        lay = box(self, vertical=True, space=0, margin=(0, 0, 0, 4))
        row = panel_header(lay, tabs=True)
        switch = style(QFrame(), "resultSwitch")
        buttons = box(switch, margin=0, space=0)
        row.addWidget(switch)
        self.group = QButtonGroup(self)
        self.views = QStackedWidget()
        for i, (text, sym) in enumerate([("结果预览", "table"), ("运行日志", "log")]):
            tab = button(text, symbol=sym, kind="tab")
            tab.setCheckable(True)
            self.group.addButton(tab, i)
            tab.toggled.connect(
                lambda on, b=tab, s=sym: b.setIcon(icon(s, GOLD if on else "#8b806b", 16))
            )
            tab.setProperty("side", "left" if i == 0 else "right")
            tab.setFixedWidth(112)
            tab.setAccessibleName(text)
            buttons.addWidget(tab)
        self.group.button(1).clicked.connect(lambda: self.views.setCurrentIndex(1))
        self.group.button(0).setChecked(True)
        row.addStretch()
        if mode in ("time", "mt"):
            sel = combo()
            sel.setMaximumWidth(270)
            sel.setMinimumWidth(146)
            sel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            sel.setPlaceholderText("选择结果表")
            sel.setEnabled(False)
            sel.setAccessibleName("选择结果表")
            setattr(owner, "preview_combo" if mode == "time" else "mt_preview_combo", sel)
            sel.currentIndexChanged.connect(
                owner._on_preview_changed if mode == "time" else owner._on_mt_preview_changed
            )
            row.addWidget(sel, 10)
            self.selector = sel
        self.find = search("定位列名")
        self.find.setFixedWidth(145)
        self.find.setToolTip("输入字段名，按回车或选择匹配项跳转到该列")
        self.find.setVisible(False)
        self.find.returnPressed.connect(lambda: self.jump(self.find.text()))
        row.addWidget(self.find)
        self.export = button("导出结果", getattr(owner, f"_on_{mode}_export"), "export")
        self.export.setEnabled(False)
        setattr(owner, mode + "_export_btn", self.export)
        row.addWidget(self.export)
        self.zoom = button("", self.focus_view, "expand", "tool", "放大结果区")
        self.zoom.setCheckable(True)
        self.zoom.setFixedSize(31, 31)
        row.addWidget(self.zoom)
        self.progress = QProgressBar()
        self.progress.hide()
        lay.addWidget(self.progress)
        self.table = Preview()
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.horizontalHeader().setDefaultSectionSize(155)
        self.table.model().modelReset.connect(self.update_data)
        self.log = style(QPlainTextEdit(), "log")
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("运行任务后，这里会显示查询进度、核对信息和保存位置。")
        self.log.textChanged.connect(self.new_log)
        for suffix, w in [("log", self.log), ("progress", self.progress), ("table", self.table)]:
            setattr(owner, mode + "_" + suffix, w)
        self.views.addWidget(self.table)
        self.views.addWidget(self.log)
        empty = QWidget()
        center = box(empty, vertical=True, space=3, margin=(4, 9, 4, 10))
        center.addStretch(1)
        self.empty_title = label("暂无查询结果", "panelTitle")
        center.addWidget(self.empty_title, 0, Qt.AlignHCenter)
        self.empty_hint = label(
            {
                "time": "选择数据表并设置时间范围后，点击「开始查询」",
                "mt": "选择数据表并输入 SN 后，点击「开始查询」",
                "bin": "输入支架码或中支撑码后，点击「开始查询」",
                "multi": "输入编码并选择目标码类别后，点击「开始转换」",
                "custom": "设置映射字段和返回列后，点击「开始查询」",
            }[mode],
            "muted",
        )
        self.guide = self.empty_hint.text()
        center.addWidget(self.empty_hint, 0, Qt.AlignHCenter)
        center.addStretch(1)
        self.views.addWidget(empty)
        self.views.setCurrentIndex(2)
        self.group.button(0).clicked.connect(self.show_data)
        self.views.currentChanged.connect(self.switch_view)
        lay.addWidget(self.views, 1)
        lay.addWidget(rule())
        footer = box(margin=(18, 4, 15, 0))
        self.note = label("等待查询", "status")
        self.note.setTextFormat(Qt.PlainText)
        self.note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.meta = label("预览上限 1,000 行", "small")
        self.copy = button(
            "复制日志", lambda: QApplication.clipboard().setText(self.log.toPlainText()), "copy", "link"
        )
        self.copy.hide()
        footer.addWidget(self.note, 1)
        footer.addWidget(self.meta)
        footer.addWidget(self.copy)
        lay.addLayout(footer)
        self.meta.setMinimumHeight(28)
        self.shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.shortcut.setContext(Qt.WindowShortcut)
        self.shortcut.activated.connect(self.focus_search)
        self.shortcut.setEnabled(False)
        self.completer = QCompleter([], self.find)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchContains)
        self.completer.activated[str].connect(self.jump)
        self.find.setCompleter(self.completer)

    def focus_search(self):
        self.find.setFocus()
        self.find.selectAll()

    def begin(self):
        self.show_data()
        self.empty_title.setText("正在处理查询")
        self.empty_hint.setText("可切换到运行日志查看详情")
        self.set_status("查询中…")
        self.progress.setFormat("正在连接数据库…")

    def switch_view(self, index):
        self.copy.setVisible(index == 1)
        self.meta.setVisible(index != 1)
        self.find.setVisible(index == 0 and self.table.model().columnCount() > 0)
        self.shortcut.setEnabled(index == 0 and self.table.model().columnCount() > 0)
        if index == 1:
            self.group.button(1).setText("运行日志")

    def show_data(self):
        self.group.button(0).setChecked(True)
        self.views.setCurrentIndex(0 if self.table.model().headers else 2)

    def new_log(self):
        if self.views.currentIndex() != 1:
            self.group.button(1).setText("运行日志 ·")

    def set_status(self, text):
        self.note.setText(text)
        self.note.setToolTip(text)

    def stopped(self, reason):
        self.set_status(reason + "，请查看运行日志")
        self.empty_title.setText(reason)
        self.empty_hint.setText("请在运行日志中查看详情")

    def focus_view(self, active):
        self.form.setVisible(not active)
        self.zoom.setIcon(icon("shrink" if active else "expand"))
        self.zoom.setToolTip("还原查询条件" if active else "放大结果区")
        if active:
            self.owner.scrollers[self.mode].verticalScrollBar().setValue(0)

    def update_data(self):
        model = self.table.model()
        result = getattr(self.owner, "_" + self.mode + "_result", None)
        self.find.clear()
        self.completer.model().setStringList(list(model.headers))
        if hasattr(self, "selector"):
            self.selector.setEnabled(bool(model.headers))
        self.show_data()
        self.switch_view(self.views.currentIndex())
        self.note.setToolTip("")
        if result is None:
            self.empty_title.setText("暂无查询结果")
            self.empty_hint.setText(self.guide)
            self.note.setText("等待查询")
            self.meta.setText("预览上限 1,000 行")
            return
        if not model.headers:
            self.note.setText("未获得结果，请查看运行日志")
            self.empty_title.setText("暂无可预览数据")
            self.empty_hint.setText("请在运行日志中查看详情")
            return
        part = result
        if "tables" in result:
            index = max(0, self.selector.currentIndex())
            part = result["tables"][index]
        total = len(part["rows"])
        elapsed = result.get("elapsed_seconds", 0)
        self.meta.setText(f"预览 {len(model.rows):,} / {total:,} 行    ·    {len(model.headers)} 列")
        counts = result.get("counts", {})
        review = sum(v for k, v in counts.items() if k != "完整命中")
        msg = "部分完成，详见日志" if result.get("partial") else "查询完成"
        if review:
            msg += f"   ·   {review:,} 项需核对"
        self.note.setText(f"{msg}   ·   耗时 {elapsed:,.2f} 秒")
        self.note.setToolTip(self.note.text())
        for i, title in enumerate(model.headers):
            w = self.table.fontMetrics().horizontalAdvance(str(title)) + 40
            self.table.setColumnWidth(i, min(350, max(193 if "Time" in title else 145, w)))
        self.table.horizontalScrollBar().setValue(0)
        self.table.verticalScrollBar().setValue(0)

    def jump(self, text):
        text = text.strip().casefold()
        if not text:
            return
        titles = [str(f).casefold() for f in self.table.model().headers]
        col = (
            titles.index(text)
            if text in titles
            else next((i for i, s in enumerate(titles) if text in s), -1)
        )
        if col < 0:
            self.note.setText("未找到匹配的列，请核对字段名")
            return
        self.table.selectColumn(col)
        self.table.horizontalScrollBar().setValue(self.table.horizontalHeader().sectionPosition(col))
        self.note.setText(self.note.toolTip())
