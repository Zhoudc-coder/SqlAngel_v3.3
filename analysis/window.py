"""可搜索、排序的本地报告，图表与导出共享同一份数据。"""

from html import escape

from PySide6.QtCore import (
    QAbstractTableModel,
    QRectF,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QTableView,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .workbook import percent


def fmt(x, h):
    if x is None:
        return "—"
    if percent(h):
        return f"{x:.2%}"
    if type(x) is float:
        return f"{x:,.8g}"
    if type(x) is int:
        return f"{x:,}"
    return str(x)


def label(s, style="label"):
    l = QLabel()
    l.setObjectName(style)
    l.setTextFormat(Qt.PlainText)
    l.setText(s)
    return l


def layout(parent=None, col=False, gap=10, margin=0):
    lay = (QVBoxLayout if col else QHBoxLayout)(parent)
    lay.setContentsMargins(margin, margin, margin, margin)
    lay.setSpacing(gap)
    return lay


class Model(QAbstractTableModel):
    def __init__(self, s):
        super().__init__()
        self.section = s

    def rowCount(self, parent=None):
        return len(self.section.rows)

    def columnCount(self, parent=None):
        return len(self.section.columns)

    def headerData(self, n, o, role):
        if role == Qt.DisplayRole:
            return self.section.columns[n] if o == Qt.Horizontal else str(n + 1)

    def data(self, index, role):
        if not index.isValid():
            return
        j = index.column()
        x = self.section.rows[index.row()][j]
        if role == Qt.DisplayRole:
            return fmt(x, self.section.columns[j])
        if role == Qt.UserRole:
            return x
        if role == Qt.ToolTipRole:
            return "<qt>" + escape(str(x)) + "</qt>" if x is not None else "未计算或不适用"
        if role == Qt.TextAlignmentRole and isinstance(x, (float, int)):
            return Qt.AlignRight | Qt.AlignVCenter


class Chart(QWidget):
    def __init__(self):
        super().__init__()
        self.items = []
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def plot(self, sec, rows, metric):
        self.items = []
        self.timeline = sec.title in ("分时趋势", "每日趋势")
        if sec.bar >= 0:
            if metric is None or metric >= len(sec.columns):
                metric = sec.bar
            h = sec.columns[metric]
            if self.timeline:
                name = None
                for row in rows:
                    if name is None:
                        name = row[0]
                    if row[0] == name and not row[1].startswith("时间"):
                        self.items.append((row[1], row[metric], fmt(row[metric], h)))
                self.items.sort()
                values = [v for _, v, _ in self.items if isinstance(v, (float, int))]
                self.scale = max(values) if values and max(values) > 0 else 1
                self.title = (
                    f"{name}   /   {h}   ·   纵轴上限 {fmt(self.scale, h)}   ·   按有记录的时段排列"
                )
                if len(values) != len(self.items):
                    self.title += "   ·   灰色表示无分母"
                self.setFixedHeight(144)
                self.setVisible(bool(values))
                self.update()
                return
            for row in rows:
                v = row[metric]
                if not isinstance(v, (int, float)):
                    continue
                name = str(row[sec.label])
                if sec.title in (
                    "SN码型分布",
                    "班次码型",
                    "班次数值",
                    "分Bin分布",
                    "生产日班次",
                    "同档汇总",
                ):
                    if "位置" in sec.columns and row[2]:
                        name = str(row[2]) + " 位 · " + name
                    if sec.title == "同档汇总":
                        name += "   ·   " + str(row[3])
                    if "尾码" in sec.columns:
                        name += f"   ·   {row[sec.columns.index('位数')]} 位 / {row[sec.columns.index('尾码')]} 尾"
                    if "档位" in sec.columns and sec.title != "同档汇总":
                        name += f"   ·   {row[3]} {row[4]}"
                    if "生产日" in sec.columns:
                        name += f"   ·   {row[2]}"
                    if "班次" in sec.columns:
                        name += f"   ·   {row[sec.columns.index('班次')]}"
                elif sec.columns[1] in ("档位", "取值", "格式"):
                    name += f"  ·  {row[1]}"
                elif sec.label == 1 and sec.columns[0] in ("数据表", "来源"):
                    name = str(row[0]) + "  ·  " + name
                self.items.append((name, v, fmt(v, h)))
                if len(self.items) == 5:
                    break
            self.scale = 1 if percent(h) else max([abs(v) for _, v, _ in self.items] + [0]) or 1
            self.title = (
                h
                + "   /   当前排序前 5 个数值"
                + ("  ·  条长表示绝对值" if any(v < 0 for _, v, _ in self.items) else "")
            )
        self.setFixedHeight(30 + 24 * len(self.items))
        self.setVisible(bool(self.items))
        self.update()

    def mouseMoveEvent(self, event):
        if not self.items:
            return
        pos = event.position()
        index = (
            int(pos.x() * len(self.items) / max(self.width(), 1))
            if self.timeline
            else int((pos.y() - 26) // 24)
        )
        if 0 <= index < len(self.items):
            name, _, value = self.items[index]
            QToolTip.showText(
                event.globalPosition().toPoint(),
                "<qt>" + escape(name + "   ·   " + value) + "</qt>",
                self,
            )
        else:
            QToolTip.hideText()

    def paintEvent(self, event):
        if not self.items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor("#77603f"))
        p.drawText(0, 0, self.width(), 22, Qt.AlignLeft | Qt.AlignVCenter, self.title)
        if self.timeline:
            span = self.width() / len(self.items)
            p.setPen(QColor("#d9cfb9"))
            p.drawLine(0, 116, self.width(), 116)
            for i, (_, v, _) in enumerate(self.items):
                if v is None:
                    p.fillRect(QRectF((i + 0.1) * span, 110, span * 0.8, 6), QColor("#aaa9a5"))
                    continue
                height = 86 * v / self.scale
                width = min(56, span * 0.8)
                p.fillRect(
                    QRectF((i + 0.5) * span - width / 2, 116 - height, width, height), QColor("#bf9457")
                )
            p.setPen(QColor("#62523b"))
            p.drawText(0, 119, self.width(), 22, Qt.AlignLeft, self.items[0][0])
            if len(self.items) > 1:
                p.drawText(0, 119, self.width(), 22, Qt.AlignRight, self.items[-1][0])
                if span >= 28:
                    for i in range(1, len(self.items) - 1):
                        if i * span > 145 and (len(self.items) - i - 1) * span > 145:
                            p.drawText(
                                int(i * span), 119, int(span), 22, Qt.AlignHCenter, self.items[i][0][-2:]
                            )
            p.end()
            return
        x = min(365, int(self.width() * 0.44))
        track = max(1, self.width() - x - 112)
        for i, (name, v, value) in enumerate(self.items):
            y = 26 + i * 24
            p.setPen(QColor("#534c41"))
            p.drawText(
                0,
                y,
                x - 12,
                22,
                Qt.AlignLeft | Qt.AlignVCenter,
                p.fontMetrics().elidedText(name, Qt.ElideMiddle, x - 14),
            )
            p.drawText(x + track, y, 112, 22, Qt.AlignRight | Qt.AlignVCenter, value)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#f2eee6"))
            p.drawRoundedRect(QRectF(x, y + 6, track, 10), 5, 5)
            p.setBrush(QColor("#c29a59" if v >= 0 else "#b67259"))
            p.drawRoundedRect(QRectF(x, y + 6, track * abs(v) / self.scale, 10), 5, 5)
        p.end()


class ReportWindow(QDialog):
    requested = Signal()
    web_requested = Signal()

    def __init__(self, report, parent=None):
        super().__init__(parent, Qt.Window)
        self.report = report
        self.setWindowTitle("SqlAngel  ·  " + report.title + "  /  数据分析")
        self.setStyleSheet("""
        QDialog {background:#f6f5f1;}
        QFrame#sheet {background:#fff;border:1px solid #d8d2c5;border-radius:12px;}
        QLabel#big {font-size:25px;font-weight:700;color:#58472e;}
        QLabel#alert {background:#fff2d9;color:#855523;border:1px solid #ebd6ae;border-radius:7px;padding:7px 12px;font-size:13px;}
        QListWidget#menu {background:transparent;border:0;font-size:14px;outline:0;}
        QListWidget#menu::item {padding:10px 10px;border-radius:7px;margin-bottom:3px;}
        QListWidget#menu::item:selected {background:#ecdfc5;color:#634923;font-weight:600;}
        QTableView {border:1px solid #e6e2d9;}
        """)
        body = layout(self, True, 12, 20)
        top = layout()
        top.addWidget(label(report.title, "title"))
        top.addWidget(label("数据分析", "badge"))
        top.addStretch()
        self.web = QPushButton("保存离线网页")
        self.web.setObjectName("secondary")
        self.web.setToolTip("另存为无脚本的单文件 HTML，包含复核明细，请保存到本机。")
        self.web.clicked.connect(self.web_requested.emit)
        top.addWidget(self.web)
        self.save = QPushButton("导出 Excel")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self.requested.emit)
        self.save.setToolTip("单独保存全部分析分表，含复核样例，不受搜索过滤影响。")
        top.addWidget(self.save)
        body.addLayout(top)
        meta = label(f"{report.project}    /    {report.created}    /    本地分析", "muted")
        meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        body.addWidget(meta)
        cards = layout(gap=12)
        for k, v in report.cards:
            f = QFrame()
            f.setObjectName("sheet")
            l = layout(f, True, 2, 12)
            l.addWidget(label(k, "muted"))
            l.addWidget(label(f"{v:,}", "big"))
            cards.addWidget(f, 1)
        body.addLayout(cards)
        if report.alerts:
            alert = label("   ".join(report.alerts), "alert")
            alert.setWordWrap(True)
            body.addWidget(alert)
        below = layout(gap=14)
        body.addLayout(below, 1)
        self.menu = QListWidget()
        self.menu.setObjectName("menu")
        self.menu.setFixedWidth(146)
        self.menu.addItems([s.title for s in report.sections] + ["统计说明"])
        below.addWidget(self.menu)
        frame = QFrame()
        frame.setObjectName("sheet")
        below.addWidget(frame, 1)
        panel = layout(frame, True, 9, 15)
        line = layout()
        self.heading = label("", "panelTitle")
        line.addWidget(self.heading)
        self.count = label("", "muted")
        line.addWidget(self.count)
        line.addStretch()
        self.indicator_box = QComboBox()
        self.indicator_box.setMaximumWidth(172)
        self.indicator_box.setToolTip("切换图表指标")
        self.indicator_box.currentIndexChanged.connect(self.redraw)
        line.addWidget(self.indicator_box)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索当前分表")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(240)
        line.addWidget(self.search)
        panel.addLayout(line)
        self.chart = Chart()
        panel.addWidget(self.chart)
        self.view = QTableView()
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setAlternatingRowColors(True)
        self.view.setWordWrap(False)
        self.view.verticalHeader().hide()
        self.view.verticalHeader().setDefaultSectionSize(34)
        self.view.setShowGrid(False)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSortIndicatorClearable(True)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSortRole(Qt.UserRole)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.view.setModel(self.proxy)
        self.view.doubleClicked.connect(self.detail)
        panel.addWidget(self.view, 1)
        self.note = label("", "muted")
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        panel.addWidget(self.note)
        self.search.textChanged.connect(self.filter)
        self.proxy.layoutChanged.connect(self.redraw)
        self.menu.currentRowChanged.connect(self.select)
        self.menu.setCurrentRow(0)
        screen = (parent.screen() if parent else QApplication.primaryScreen()).availableGeometry()
        self.resize(min(1160, screen.width() - 34), min(800, screen.height() - 52))

    def detail(self, index):
        if not index.isValid():
            return
        sec = self.model.section
        record = sec.rows[self.proxy.mapToSource(index).row()]
        dlg = QDialog(self)
        dlg.setWindowTitle(sec.title + " · 明细")
        from PySide6.QtWidgets import QPlainTextEdit

        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setPlainText(
            "\n\n".join(f"{key}   {v if v is not None else '—'}" for key, v in zip(sec.columns, record))
        )
        layout(dlg, margin=14).addWidget(edit)
        dlg.resize(min(self.width() - 40, 700), min(self.height() - 40, 500))
        dlg.exec()
        dlg.deleteLater()

    def select(self, i):
        from .engine import Section

        self.view.setSortingEnabled(False)
        self.search.clear()
        self.view.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        rep = self.report
        sec = (
            rep.sections[i]
            if i < len(rep.sections)
            else Section(
                "统计说明",
                ["范围", "内容"],
                [["本次查询", s] for s in rep.notes] + [[s.title, s.note] for s in rep.sections],
                "双击行可查看或复制完整内容。导出包含所有分表及统计说明。",
                -1,
            )
        )
        model = Model(sec)
        self.proxy.setSourceModel(model)
        self.model = model
        self.indicator_box.blockSignals(True)
        self.indicator_box.clear()
        if sec.bar >= 0:
            for j, h in enumerate(sec.columns):
                if j != sec.label and (
                    j == sec.bar or any(isinstance(r[j], (float, int)) for r in sec.rows[:100])
                ):
                    self.indicator_box.addItem("指标 · " + h, j)
            self.indicator_box.setCurrentIndex(self.indicator_box.findData(sec.bar))
        self.indicator_box.blockSignals(False)
        self.indicator_box.setVisible(self.indicator_box.count() > 0)
        self.heading.setText(sec.title)
        self.note.setText(sec.note)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(-1, Qt.AscendingOrder)
        self.view.setWordWrap(sec.title == "统计说明")
        for j, h in enumerate(sec.columns):
            width = max(self.view.fontMetrics().horizontalAdvance(h) + 42, 76)
            if h in (
                "字段",
                "目标列",
                "时间依据",
                "区间",
                "对应时间",
                "输入或SN",
                "档位",
                "生产日",
                "来源",
                "数据表",
                "取值",
                "输入码",
                "识别码型",
                "时段",
                "采用时间",
                "范围",
            ):
                width = max(
                    width,
                    min(
                        420,
                        max(
                            [
                                self.view.fontMetrics().horizontalAdvance(str(row[j])) + 28
                                for row in sec.rows[:80]
                            ]
                            + [120]
                        ),
                    ),
                )
            if h == "说明":
                width = 480
            self.view.setColumnWidth(j, width)
        if sec.title == "统计说明":
            self.view.resizeRowsToContents()
        else:
            self.view.verticalHeader().resetDefaultSectionSize()
            self.view.verticalHeader().setDefaultSectionSize(34)
        self.view.scrollToTop()
        self.view.horizontalScrollBar().setValue(0)
        self.redraw()

    def filter(self, s):
        self.proxy.setFilterFixedString(s)
        self.redraw()

    def redraw(self):
        model = self.proxy.sourceModel()
        if model is None or model is not getattr(self, "model", None):
            return
        n = self.proxy.rowCount()
        self.count.setText(f"{n:,} / {len(model.section.rows):,} 项")
        rows = (
            model.section.rows[self.proxy.mapToSource(self.proxy.index(i, 0)).row()] for i in range(n)
        )
        self.chart.plot(model.section, rows, self.indicator_box.currentData())
