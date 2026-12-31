"""导航、查询表单和结果工作区。查询任务仍交给主窗口的后台任务入口。"""

from PySide6.QtCore import Qt, QDateTime, QTime, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QShortcut, QKeySequence
from .messages import MessageBox
from .insights import Insights
from config.projects import active
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QGridLayout,
    QButtonGroup,
    QStackedWidget,
    QScrollArea,
    QPlainTextEdit,
    QListWidgetItem,
    QLineEdit,
    QCheckBox,
    QDateTimeEdit,
    QSizePolicy,
)
from core.multi_code import CA_ARM
from .art import LOGO, Watermark, picture, icon
from .components import (
    box,
    button,
    combo,
    glyph,
    style,
    label,
    rule,
    field,
    panel,
    search,
    Choices,
    Results,
    GOLD,
)

PAGES = [
    ("time", "时间范围查询", "clock", "按 TestTime 查询生产记录，完成一张表即自动保存。"),
    ("mt", "多表查找", "layers", "用同一批 SN 匹配多张表，按输入顺序汇总结果。"),
    ("bin", "分Bin信息查询", "bin", "通过支架码或中支撑码，追溯最新绑定与分 Bin 数据。"),
    ("multi", "多码转换", "swap", "自动识别输入码类型，批量查找对应的目标编码。"),
    ("custom", "自定义查询", "sliders", "自选数据表、映射字段和需要返回的列。"),
]


def check(title, on=False, tip=""):
    w = QCheckBox(title)
    w.setChecked(bool(on))
    w.setCursor(Qt.PointingHandCursor)
    if tip:
        w.setToolTip(tip)
    return w


class Workspace:
    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        self.insights = {}
        shell = box(root, space=0)
        self.rail = style(QFrame(), "rail")
        self.rail.setFixedWidth(204)
        side = box(self.rail, vertical=True, margin=(0, 24, 0, 20), space=0)
        brand = box(margin=(18, 0, 8, 0), space=10)
        brand.addWidget(picture(LOGO, 42, 42))
        brand.addWidget(label("SqlAngel", "brand"))
        brand.addStretch()
        side.addLayout(brand)
        side.addSpacing(17)
        items = box(vertical=True, margin=(13, 0, 13, 0), space=5)
        self.project_combo = combo()
        self.project_combo.setAccessibleName("切换项目")
        for project in self.config["projects"]:
            self.project_combo.addItem(project["name"], project["id"])
        self.project_combo.addItem("＋ 新增项目…", None)
        self.project_combo.setCurrentIndex(self.project_combo.findData(self.config["active_project"]))
        self.project_combo.activated.connect(self._choose_project)
        items.addWidget(label("   当前项目", "eyebrow"))
        items.addWidget(self.project_combo)
        items.addSpacing(6)
        items.addSpacing(5)
        self.navigation = QButtonGroup(root)
        self.tabs = QStackedWidget()
        self.nav = []
        self.scrollers = {}
        self.results = {}
        for i, (mode, title, symbol, desc) in enumerate(PAGES):
            b = button("   " + title, symbol=symbol, kind="nav", tip=title + f"  Alt+{i + 1}")
            b.setCheckable(True)
            b.toggled.connect(
                lambda on, s=symbol, w=b: w.setIcon(icon(s, "#927649" if on else "#9a8768", 19))
            )
            self.navigation.addButton(b, i)
            self.nav.append(b)
            items.addWidget(b)
            hot = QShortcut(QKeySequence(f"Alt+{i + 1}"), root)
            hot.activated.connect(b.click)
        side.addLayout(items)
        side.addWidget(Watermark("wings.svg", 0.52), 1)
        tools = box(vertical=True, margin=(13, 0, 13, 0), space=4)
        from .offline import Offline
        self.shift_bounds=(480,1200)
        self.offline=Offline(self)
        tools.addWidget(self.offline.entry)
        self.schema_btn = button("   结构核对", self._schema, "schema", "nav")
        self.settings_btn = button("   连接设置", self._open_settings, "gear", "nav")
        self.project_btn = button("   项目配置", self._edit_project, "sliders", "nav")
        tools.addWidget(self.project_btn)
        tools.addWidget(self.schema_btn)
        tools.addWidget(self.settings_btn)
        tools.addSpacing(12)
        tools.addWidget(rule("railRule"))
        side.addLayout(tools)
        target = box(margin=(22, 18, 18, 0), space=12)
        target.addWidget(glyph("db", "#a48b60", 23))
        state = box(vertical=True, space=1)
        self.dbname = label("", "dbTitle")
        self.dbname.setTextFormat(Qt.PlainText)
        self.dbname.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        state.addWidget(self.dbname)
        state.addWidget(label("SQL Server", "eyebrow"))
        target.addLayout(state, 1)
        side.addLayout(target)
        self._refresh_target()
        shell.addWidget(self.rail)
        shell.addWidget(self.tabs, 1)
        for mode, title, symbol, desc in PAGES:
            scroll = style(QScrollArea(), "scroll")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            self.scrollers[mode] = scroll
            page = style(QWidget(), "ground")
            main = box(page, vertical=True, margin=(25, 21, 25, 20), space=17)
            head = box(space=12)
            titlebox = box(vertical=True, space=3)
            titlebox.addWidget(label(title, "title"))
            desc = self._project_issue(mode) or desc
            subtitle = label(desc, "subtitle")
            subtitle.setWordWrap(True)
            subtitle.setToolTip(desc)
            subtitle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            titlebox.addWidget(subtitle)
            head.addLayout(titlebox, 3)
            head.addWidget(Watermark("wings.svg", 0.56), 1)
            head.addWidget(glyph("shield", GOLD, 17))
            head.addWidget(label("只读查询", "muted"))
            self.insights[mode] = Insights(self, mode, head, active(self.config)["name"])
            head.addSpacing(4)
            head.addWidget(
                button(
                    " 导出目录",
                    lambda checked=False, m=mode: self._open_folder(m),
                    "folder",
                    tip="打开默认导出目录，时间查询优先打开本批目录",
                )
            )
            main.addLayout(head)
            form = QWidget()
            cells = box(form, space=16)
            first, second = getattr(self, f"_form_{mode}")()
            left = 42 if mode in ("time", "mt", "custom") else 49
            cells.addWidget(first, left)
            cells.addWidget(second, 100 - left)
            form.setMinimumHeight(355 if mode != "custom" else 385)
            form.setMaximumHeight(425)
            main.addWidget(form, 46)
            result = Results(self, mode, form)
            self.results[mode] = result
            main.addWidget(result, 54)
            page.setMinimumWidth(825)
            scroll.setWidget(page)
            self.tabs.addWidget(scroll)
        self.navigation.idClicked.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(lambda i: self.nav[i].setChecked(True))
        self.nav[0].setChecked(True)
        if self.registry.tables:
            self._on_custom_load()
        self.custom_lookup_combo.currentIndexChanged.connect(self._custom_source_preview)
        self.custom_log.clear()
        self.results["custom"].group.button(1).setText("运行日志")
        self.custom_table_combo.currentIndexChanged.connect(lambda *_: self._on_custom_load())

    def _refresh_target(self):
        name = str(self.config["connection"].get("database") or "未设置数据库")
        self.dbname.setText(self.dbname.fontMetrics().elidedText(name, Qt.ElideRight, 123))
        self.dbname.setToolTip("配置的目标数据库 · " + name + "（不表示连接状态）")

    def _open_folder(self, mode):
        dest = self.output_dir
        if mode == "time" and self._time_save_dir_current and self._time_save_dir_current.is_dir():
            dest = self._time_save_dir_current
        if not dest.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(dest.resolve()))):
            MessageBox.warning(self, "无法打开目录", str(dest))

    def _center_on_screen(self):
        screen = QGuiApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            self.resize(min(1380, max(720, area.width() - 64)), min(900, max(520, area.height() - 68)))
            self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_workspace()

    def _fit_workspace(self):
        if hasattr(self, "rail"):
            self.rail.setFixedWidth(187 if self.width() < 1150 else 204)
            compact = self.height() < 760
            for r in self.results.values():
                r.setMinimumHeight(194 if compact else 246)
                r.form.setMinimumHeight(
                    (333 if r.mode == "custom" else 312)
                    if compact
                    else (385 if r.mode == "custom" else 355)
                )

    def _pick(self, mode, lay, head):
        choices = Choices()
        badge = label("", "badge")
        head.insertWidget(2, badge, 0, Qt.AlignVCenter)
        head.addWidget(
            button(
                "全选",
                lambda: choices.bulk(True),
                kind="headerAction",
                tip="选择所有项，含被筛选隐藏的项",
            )
        )
        head.addWidget(
            button("清空", lambda: choices.bulk(False), kind="headerAction", tip="清除全部勾选")
        )
        custom = mode == "custom"
        if mode != "multi":
            line = search("搜索字段名" if custom else "搜索数据表")
            row = box(space=6)
            row.addWidget(line, 1)
            visible = button("选中匹配项", lambda: choices.bulk(True, True), kind="link")
            visible.hide()
            line.textChanged.connect(lambda text: visible.setVisible(bool(text.strip())))
            row.addWidget(visible)
            lay.addLayout(row)
            if mode == "time":
                self.table_filter, self.table_list = line, choices
                line.textChanged.connect(self._filter_tables)
            elif mode == "mt":
                self.mt_filter, self.mt_table_list = line, choices
                line.textChanged.connect(self._filter_mt_tables)
            else:
                self.custom_output_filter, self.custom_output_list = line, choices
                line.textChanged.connect(self._filter_custom_output)
        else:
            self.multi_category_list = choices
        if not custom:
            for key, title in (
                self.registry.labels
                if mode == "multi"
                else [(None, t) for t in self.registry.table_names()]
            ):
                item = QListWidgetItem(title)
                if key:
                    item.setData(Qt.UserRole, key)
                item.setToolTip(title + " · " + self.registry.codes.describe(key) if key else title)
                if key == CA_ARM:
                    item.setToolTip(item.toolTip() + "\n项目二方案二 · CA 模组，按 SNB、SNC 分列")
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if key in {"Bracket_SN", "CS_SN", "SN48"} else Qt.Unchecked)
                item.setIcon(icon("bin" if key else "table", "#ac9b7d", 15))
                choices.addItem(item)
        choices.bind_count(badge)
        lay.addWidget(choices, 1)
        choices.setAccessibleName({"multi": "目标码类别", "custom": "返回字段"}.get(mode, "数据表"))

    def _list_panel(self, mode):
        w, lay, head = panel(
            {"multi": "目标码类别", "custom": "返回字段"}.get(mode, "数据表"),
            "columns" if mode in ("custom", "multi") else "table",
        )
        self._pick(mode, lay, head)
        return w, lay

    def _codes(self, mode, lay, head, placeholder):
        imp = button(
            " 导入文件",
            getattr(self, f"_on_{mode}_import"),
            "import",
            "headerAction",
            "从 CSV、XLSX 或 XLSM 导入查找列",
        )
        setattr(self, mode + "_import_btn", imp)
        head.addWidget(imp)
        codes = QPlainTextEdit()
        codes.setLineWrapMode(QPlainTextEdit.NoWrap)
        codes.setPlaceholderText(placeholder)
        codes.setAccessibleName("输入码，每行一个")
        codes.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        codes.setMinimumHeight(65)
        setattr(self, mode + "_codes", codes)
        if mode == "custom":
            self.source_stack = QStackedWidget()
            self.source_stack.addWidget(codes)
            self.import_preview = QPlainTextEdit()
            self.import_preview.setReadOnly(True)
            self.source_stack.addWidget(self.import_preview)
            lay.addWidget(self.source_stack, 1)
        else:
            lay.addWidget(codes, 1)
        dedup = check("输入码去重", tip="仅保留相同输入的第一次出现，其余行写入核对文件")
        setattr(self, mode + "_dedup", dedup)
        count = label("0 行", "badge" if mode == "mt" else "small")
        if mode == "custom":
            self.source_count = count

        def changed(*_):
            count.setText(f"{0 if codes.document().isEmpty() else codes.blockCount():,} 行")

        codes.blockCountChanged.connect(changed)
        codes.textChanged.connect(changed)
        if mode == "mt":
            # 多表页将去重选项放入下方选项网格，输入行数跟随标题。
            head.insertWidget(2, count, 0, Qt.AlignVCenter)
        else:
            row = box()
            row.addWidget(dedup)
            row.addStretch()
            row.addWidget(count)
            lay.addLayout(row)

    def _actions(self, mode, lay):
        lay.addWidget(rule())
        row = box(space=6 if mode == "mt" else 8)
        if mode != "custom":
            fmt = combo(["xlsx", "csv"], 94)
            fmt.setAccessibleName("导出格式")
            setattr(self, mode + "_format", fmt)
            row.addWidget(label("导出格式"))
            row.addWidget(fmt)
            if mode == "mt":
                fmt.currentTextChanged.connect(self._on_mt_format_changed)
                self.mt_parallel = combo(["串行", "并行 2 表", "并行 3 表"], 120)
                self.mt_parallel.setAccessibleName("多表查询方式")
                self.mt_parallel.setToolTip("查询方式。每路使用独立只读连接，服务器负载高时请用串行")
                row.addWidget(self.mt_parallel)
        else:
            row.addWidget(self.custom_keep_latest)
        row.addStretch()
        if mode == "custom":
            self.custom_cancel_btn = button("取消", self._on_custom_cancel)
            self.custom_cancel_btn.hide()
            row.addWidget(self.custom_cancel_btn)
        go = button(
            " 开始转换" if mode == "multi" else " 开始查询",
            getattr(self, f"_on_{mode}_query"),
            "play",
            "primary",
        )
        setattr(self, mode + "_query_btn", go)
        row.addWidget(go)
        lay.addLayout(row)

    def _form_time(self):
        left, _ = self._list_panel("time")
        w, lay, head = panel("查询条件", "sliders")
        self.ranges = style(QFrame(), "segment")
        shortcuts = box(self.ranges, margin=3, space=1)
        self.quick = []
        for i, name in enumerate(("近 24 小时", "今天", "昨天")):
            b = button(name, lambda on=False, k=i: self._set_range(k), kind="seg")
            b.setCheckable(True)
            self.quick.append(b)
            shortcuts.addWidget(b)
        head.addWidget(self.ranges)
        now = QDateTime.currentDateTime()
        self.time_start = QDateTimeEdit(now.addDays(-1))
        self.time_end = QDateTimeEdit(now)
        dates = box(space=12)
        for name, ed in [("开始时间", self.time_start), ("结束时间", self.time_end)]:
            ed.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
            ed.setCalendarPopup(True)
            ed.setAccessibleName(name)
            ed.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            ed.dateTimeChanged.connect(self._clear_range)
            dates.addLayout(field(name, ed), 1)
        lay.addStretch(1)
        lay.addLayout(dates)
        self.sn_filter = QLineEdit()
        self.sn_filter.setClearButtonEnabled(True)
        self.sn_filter.setPlaceholderText("可选，使用 % 匹配任意字符")
        lay.addLayout(field("SN 过滤", self.sn_filter))
        row = box(space=22)
        self.include_end = check("含整个结束秒", True, "连续批次共用时间边界时，请取消勾选。")
        self.include_end.toggled.connect(self._clear_range)
        self.time_include_all = check(
            "导出全部字段",
            self.config["app"].get("time_query_include_all", False),
            "不含 TestData 和 JsonData",
        )
        row.addWidget(self.include_end)
        row.addWidget(self.time_include_all)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch(1)
        self._actions("time", lay)
        return left, w

    def _clear_range(self, *_):
        for btn in self.quick:
            btn.setChecked(False)

    def _set_range(self, index):
        now = QDateTime.currentDateTime()
        if index == 0:
            # 终点包含整秒，起点必须向后移一秒，才恰好覆盖 86400 秒。
            start, end = now.addSecs(1 - 86400), now
        else:
            day = now.date().addDays(1 - index)
            start, end = QDateTime(day, QTime(0, 0)), QDateTime(day, QTime(23, 59, 59))
        self.time_start.setDateTime(start)
        self.time_end.setDateTime(end)
        self.include_end.setChecked(True)
        self._clear_range()
        self.quick[index].setChecked(True)

    def _form_mt(self):
        left, _ = self._list_panel("mt")
        w, lay, head = panel("输入 SN", "bin")
        self._codes("mt", lay, head, "每行一个 SN，可批量粘贴或导入文件")
        self.mt_keep_latest = check("仅保留最新记录")
        self.mt_include_all = check("导出全部字段", tip="不含 TestData 和 JsonData")
        self.mt_same_file = check("合并为一个工作簿", tip="仅限 Excel 格式，每张表独立工作表")
        options = QGridLayout()
        options.setContentsMargins(0, 0, 0, 0)
        options.setHorizontalSpacing(16)
        options.setVerticalSpacing(9)
        options.setColumnStretch(0, 1)
        options.setColumnStretch(1, 1)
        options.addWidget(self.mt_dedup, 0, 0)
        options.addWidget(self.mt_keep_latest, 1, 0)
        options.addWidget(self.mt_include_all, 0, 1)
        options.addWidget(self.mt_same_file, 1, 1)
        lay.addLayout(options)
        self._actions("mt", lay)
        return left, w

    def _anchor_info(self):
        return "\n".join(
            f"{kind}    {self.registry.codes.describe(kind)}" for kind in ("Bracket_SN", "CS_SN")
        )

    def _form_bin(self):
        left, layout, header = panel("输入查询码", "bin")
        self._codes("bin", layout, header, "每行一个码，可批量粘贴\n\n" + self._anchor_info())
        layout.addWidget(label("按当前项目的 Bracket_SN 和 CS_SN 规则识别。", "muted"))
        w, lay, head = panel("查询选项", "sliders")
        amount = label("", "badge")
        head.addWidget(amount, 0, Qt.AlignVCenter)
        key = style(QFrame(), "key")
        group = box(key, vertical=True, space=6, margin=(15, 12, 15, 12))
        self.bin_key_only = style(check("仅查询关键分Bin信息"), "emphasis")
        self.bin_key_only.setChecked(
            bool(self.registry.key_selection()) and not self.registry.bin_mapping["steps"]
        )
        group.addWidget(self.bin_key_only)
        group.addWidget(
            label(
                "12 项 · 外侧厚度暂按 12 月列名，空值不补"
                if self.registry.provisional
                else "已配置 12 项 · 可在项目配置中调整"
                if self.registry.key_selection()
                else "请在项目配置中选择 12 个字段",
                "muted",
            )
        )
        info = button("查看 12 项字段", self._key_fields, kind="link")
        group.addWidget(info, 0, Qt.AlignLeft)
        lay.addStretch()
        lay.addWidget(key)
        self.bin_include_code = check(
            "首列加“查询码”", self.config["app"].get("include_query_code", True)
        )

        def count(*_):
            try:
                n = len(
                    self.registry.bin_headers(
                        self.bin_include_code.isChecked(), self.bin_key_only.isChecked()
                    )
                )
            except ValueError:
                amount.setText("请核对字段映射")
                return
            amount.setText(f"导出 {n} 列")

        self.bin_key_only.toggled.connect(count)
        self.bin_include_code.toggled.connect(count)
        count()
        lay.addWidget(self.bin_include_code)
        lay.addStretch()
        self._actions("bin", lay)
        return left, w

    def _key_fields(self):
        from .dialogs import key_fields

        try:
            key_fields(self, self.registry)
        except ValueError as exc:
            MessageBox.warning(self, "字段映射异常", str(exc))

    def _form_multi(self):
        w, lay, head = panel("输入编码", "swap")
        self._codes("multi", lay, head, "每行一个码，可混合输入多种编码\n\n" + self._anchor_info())
        self.multi_codes.textChanged.connect(self._on_multi_codes_edited)
        self.multi_include_input = check("首列加输入码", True)
        lay.addWidget(self.multi_include_input)
        self._actions("multi", lay)
        right, _ = self._list_panel("multi")
        return w, right

    def _form_custom(self):
        w, lay, head = panel("数据源", "db")
        self.custom_table_combo = combo(self.registry.table_names())
        self.custom_load_btn = button(
            "重新加载", self._on_custom_load, kind="link", tip="重新加载列配置并清空返回字段选择"
        )
        row = box(space=5)
        row.addWidget(self.custom_table_combo, 1)
        row.addWidget(self.custom_load_btn)
        lay.addLayout(row)
        pairs = box()
        self.custom_lookup_combo = combo()
        self.custom_map_combo = combo()
        pairs.addLayout(field("查找列", self.custom_lookup_combo), 1)
        pairs.addLayout(field("映射字段", self.custom_map_combo), 1)
        lay.addLayout(pairs)
        self._codes("custom", lay, head, "每行一个查找值，或从文件导入")
        right, other = self._list_panel("custom")
        self.custom_keep_latest = check("仅保留最新记录", True)
        self._actions("custom", other)
        return w, right

    def _custom_source_preview(self, *_):
        col = self.custom_lookup_combo.currentData()
        if col is None or self._custom_file is None:
            self.source_stack.setCurrentIndex(0)
            n = 0 if self.custom_codes.document().isEmpty() else self.custom_codes.blockCount()
            self.source_count.setText(f"{n:,} 行")
            return
        sheet, has_header, _ = self._custom_file
        start = int(has_header)
        raw = sheet.rows[start : start + 100]
        values = [str(row[col]) if col < len(row) and row[col] is not None else "" for row in raw]
        self.import_preview.setPlainText("\n".join(values))
        self.source_stack.setCurrentIndex(1)
        self.source_count.setText(f"预览 {len(raw)} / {len(sheet.rows) - start:,} 行")
        self.import_preview.setToolTip("原始列预览，空值及异常在提交时核对。切换查找列可恢复手动输入。")
