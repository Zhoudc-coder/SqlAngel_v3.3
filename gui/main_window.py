# -*- coding: utf-8 -*-
"""SqlAngel 五个查询模块的后台任务、输入校验、预览及导出。"""

from __future__ import annotations

import datetime as _dt
import threading
from copy import deepcopy
from config.projects import active, normalize, new_project
from config.schema import save_config
from pathlib import Path

from PySide6.QtCore import Qt, Slot
from .messages import MessageBox
from PySide6.QtWidgets import (
    QComboBox,
    QInputDialog,
    QFileDialog,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
)

from .workspace import Workspace
from .access import authorize
from .preview import Preview
from core import exporter, intake
from core.multi_code import detect_code_type_by_header
from core.registry import Registry
from core.time_query import time_bounds

from .import_dialog import ImportDialog
from .settings_dialog import SettingsDialog
from .workers import (
    ExportSheets,
    Worker,
    make_bin_task,
    make_custom_query_task,
    make_export_task,
    make_multi_code_task,
    make_multi_table_task,
    make_schema_task,
    make_time_task,
)

PREVIEW_ROW_CAP = 1000


def _ts() -> str:
    return _dt.datetime.now().strftime("%Y%m%d_%H%M%S")


class MainWindow(Workspace, QMainWindow):
    def __init__(self, config: dict, config_path: Path, output_dir: Path, registry: Registry):
        super().__init__()
        self.config = normalize(config)
        self.config_path = config_path
        self.output_dir = output_dir
        self.registry = Registry(active(self.config)) if "projects" in config else registry
        self._configuration_open = False
        self.resize(1200, 800)
        self._workspace()
        self._center_on_screen()

    def _workspace(self):

        self._sources = {}
        self._busy_modes = set()
        self._workers: set[Worker] = set()
        self._export_context: dict[Worker, tuple[QPushButton, QPushButton, QPlainTextEdit, Path]] = {}
        self._bin_result: dict | None = None
        self._time_result: dict | None = None
        self._multi_result: dict | None = None
        self._multi_forced_type: str | None = None
        self._custom_result: dict | None = None
        self._custom_file = None
        self._custom_loaded_table: str | None = None
        self._custom_cancel_event: threading.Event | None = None
        self._mt_result: dict | None = None
        self._time_save_dir_current: Path | None = None

        self.setWindowTitle("SqlAngel · " + active(self.config)["name"] + " · 生产数据查询")
        self._build_ui()
        for mode in ("bin", "mt", "multi", "custom"):
            getattr(self, mode + "_codes").textChanged.connect(lambda m=mode: self._edited(m))
            getattr(self, mode + "_dedup").toggled.connect(lambda _, m=mode: self._invalidate(m))
        self.custom_lookup_combo.currentIndexChanged.connect(lambda i: self._invalidate("custom"))
        self.custom_lookup_combo.currentIndexChanged.connect(
            lambda i: self.custom_codes.setReadOnly(self.custom_lookup_combo.currentData() is not None)
        )
        for mode, toggles, lists in [
            ("mt", [self.mt_keep_latest, self.mt_include_all], [self.mt_table_list]),
            ("multi", [self.multi_include_input], [self.multi_category_list]),
            ("bin", [self.bin_include_code, self.bin_key_only], []),
            ("custom", [self.custom_keep_latest], [self.custom_output_list]),
            ("time", [self.include_end, self.time_include_all], [self.table_list]),
        ]:
            for box in toggles:
                box.toggled.connect(lambda _, m=mode: self._invalidate(m))
            for widget in lists:
                widget.itemChanged.connect(lambda _, m=mode: self._invalidate(m))
        self.custom_table_combo.currentTextChanged.connect(lambda _: self._invalidate("custom"))
        self.custom_map_combo.currentTextChanged.connect(lambda _: self._invalidate("custom"))
        self.time_start.dateTimeChanged.connect(lambda _: self._invalidate("time"))
        self.time_end.dateTimeChanged.connect(lambda _: self._invalidate("time"))
        self.sn_filter.textChanged.connect(lambda _: self._invalidate("time"))
        if self.registry.tables and (
            not self.config["connection"].get("server", "").strip()
            or not self.config["connection"].get("database", "").strip()
        ):
            self.schema_btn.setEnabled(False)
            for mode, result in self.results.items():
                result.empty_title.setText("等待设置连接")
                result.guide = "请在左侧「连接设置」中填写当前项目的数据源"
                result.empty_hint.setText(result.guide)
                getattr(self, mode + "_query_btn").setEnabled(False)
                if mode != "time":
                    getattr(self, mode + "_import_btn").setEnabled(False)
        if not self.registry.tables:
            for result in self.results.values():
                result.empty_title.setText("等待配置表结构")
                result.guide = "在左侧「项目配置」中打开「表结构与关联」"
                result.empty_hint.setText(result.guide)
            self.schema_btn.setEnabled(False)
            self.custom_load_btn.setEnabled(False)
            for mode in ("mt", "time", "custom", "multi", "bin"):
                getattr(self, mode + "_query_btn").setEnabled(False)
                if mode != "time":
                    getattr(self, mode + "_import_btn").setEnabled(False)

    # ---------------- 工具 ----------------
    @staticmethod
    def _log(log: QPlainTextEdit, msg: str) -> None:
        log.appendPlainText(msg)

    @staticmethod
    def _log_query_speed(log: QPlainTextEdit, count: int, elapsed: float, count_basis: str) -> None:
        rate = f"{count / elapsed:,.1f} 条/秒" if elapsed > 0 else "—"
        log.appendPlainText(
            f"总查询量 {count:,} 条（{count_basis}），查询耗时 {elapsed:,.3f} 秒，平均查询速度 {rate}。"
        )

    @staticmethod
    def _ensure_suffix(path: str, suffix: str) -> str:
        if not path.lower().endswith(suffix):
            return path + suffix
        return path

    def _start_worker(self, worker: Worker) -> None:
        self._workers.add(worker)
        if hasattr(worker, "metrics_folder") and getattr(worker, "mode", None) in self.insights:
            worker.finished_ok.connect(self.insights[worker.mode].ready)
        if getattr(worker, "mode", None) in self.results:
            self._log(
                getattr(self, worker.mode + "_log"),
                "项目 · "
                + active(self.config)["name"]
                + "    数据库 · "
                + self.config["connection"]["database"],
            )
        self._lock_projects(True)
        worker.finished.connect(self._release_worker)
        worker.start()

    @Slot()
    def _release_worker(self) -> None:
        worker = self.sender()
        self._workers.discard(worker)
        self._lock_projects(bool(self._workers))
        worker.deleteLater()

    def _start_export(
        self,
        jobs: list[tuple[Path, ExportSheets]],
        fmt: str,
        target: Path,
        export_button: QPushButton,
        query_button: QPushButton,
        log: QPlainTextEdit,
    ) -> None:
        export_button.setEnabled(False)
        query_button.setEnabled(False)
        mode = next(
            m
            for m in ("time", "mt", "bin", "multi", "custom")
            if getattr(self, m + "_export_btn") is export_button
        )
        result = getattr(self, "_" + mode + "_result")
        if len(jobs) > 1:
            folder = target / ("批量导出_" + _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
            jobs = [(folder / path.name, sheets) for path, sheets in jobs]
            target = folder
        self._log(log, f"正在导出到：{target}")
        self.results[mode].set_status(f"正在导出到 {target}")
        worker = Worker(make_export_task(jobs, fmt, result))
        worker.mode = mode
        if mode != "time":
            self._busy(mode, True)
        else:
            self._time_busy(True)
        self._export_context[worker] = (export_button, query_button, log, target)
        worker.finished_ok.connect(self._on_export_done)
        worker.failed.connect(self._on_export_failed)
        self._start_worker(worker)

    @Slot(object)
    def _on_export_done(self, _result) -> None:
        export_button, query_button, log, target = self._export_context.pop(self.sender())
        if self.sender().mode != "time":
            self._busy(self.sender().mode, False)
        else:
            self._time_busy(False)
        export_button.setEnabled(True)
        query_button.setEnabled(True)
        self.results[self.sender().mode].set_status(f"已导出到 {target}")
        self._log(log, f"已导出：{target}")
        MessageBox.information(self, "导出完成", f"已导出到：\n{target}\n核对清单：\n{_result}")

    @Slot(str)
    def _on_export_failed(self, msg: str) -> None:
        export_button, query_button, log, _ = self._export_context.pop(self.sender())
        if self.sender().mode != "time":
            self._busy(self.sender().mode, False)
        else:
            self._time_busy(False)
        export_button.setEnabled(True)
        query_button.setEnabled(True)
        self.results[self.sender().mode].set_status("导出失败，请查看运行日志")
        self._log(log, f"导出失败：{msg}")
        MessageBox.critical(self, "导出失败", msg)

    def _fill_table(
        self,
        table: Preview,
        headers: list[str],
        rows: list[list],
        cap: int = PREVIEW_ROW_CAP,
        log: QPlainTextEdit | None = None,
    ) -> None:
        table.reset_data(headers, rows[:cap])
        if len(rows) > cap and log is not None:
            self._log(log, f"（预览仅显示前 {cap} 行，导出时包含全部 {len(rows)} 行）")

    def _set_all_tables(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        if self.table_list.isEnabled():
            for i in range(self.table_list.count()):
                self.table_list.item(i).setCheckState(state)

    def _filter_tables(self, text: str) -> None:
        for i in range(self.table_list.count()):
            item = self.table_list.item(i)
            item.setHidden(text.lower() not in item.text().lower())

    def _date_epoch(self) -> str:
        return str(self.config["app"].get("date_epoch", "1900-01-01") or "1900-01-01")

    def _time_save_dir(self) -> Path:
        """时间范围查询“查完一张立即存一张”的保存目录（不含运行时间戳）。

        优先取 config.json 的 app.time_save_dir；为空则默认“程序目录/多表时间范围查询”。
        """
        cfg = str(self.config["app"].get("time_save_dir") or "").strip()
        if cfg:
            return Path(cfg)
        return self.config_path.parent / "多表时间范围查询"

    def _time_save_dir_for_run(self) -> Path:
        ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        cfg = str(self.config["app"].get("time_save_dir") or "").strip()
        root = Path(cfg) if cfg else self.config_path.parent
        return root / f"多表时间范围查询_{ts}"

    def _invalidate(self, mode):
        if mode in self._busy_modes:
            return
        self.insights[mode].clear()
        if getattr(self, "_" + mode + "_result", None) is not None:
            setattr(self, "_" + mode + "_result", None)
            getattr(self, mode + "_export_btn").setEnabled(False)
            w = getattr(self, mode + "_table")
            w.clear()
            if mode in ("mt", "time"):
                (self.mt_preview_combo if mode == "mt" else self.preview_combo).clear()

    def _edited(self, mode):
        if self._sources.pop(mode, None) is not None:
            self._log(getattr(self, mode + "_log"), "输入已编辑，后续核对行号按当前输入框重新计算。")
        self._invalidate(mode)

    def _busy(self, mode, active):
        if active:
            self._busy_modes.add(mode)
        else:
            self._busy_modes.discard(mode)
        for end in ("_codes", "_dedup", "_import_btn", "_query_btn"):
            getattr(self, mode + end).setEnabled(not active)
        extras = {
            "custom": [
                self.custom_table_combo,
                self.custom_lookup_combo,
                self.custom_map_combo,
                self.custom_load_btn,
                self.custom_output_list,
                self.custom_keep_latest,
            ],
            "mt": [self.mt_parallel, self.mt_table_list, self.mt_keep_latest, self.mt_include_all],
            "multi": [self.multi_category_list, self.multi_include_input],
            "bin": [self.bin_include_code, self.bin_key_only],
        }
        for widget in extras[mode]:
            widget.setEnabled(not active)
        getattr(self, mode + "_export_btn").setEnabled(
            not active and getattr(self, "_" + mode + "_result") is not None
        )

    def _begin_import(self, mode):
        from functools import partial

        path, _ = QFileDialog.getOpenFileName(
            self, "导入查找文件", str(self.output_dir), "表格文件 (*.xlsx *.xlsm *.csv)"
        )
        if not path:
            return
        self._busy(mode, True)
        worker = Worker(partial(intake.preview_file, path))
        worker.mode = mode
        worker.finished_ok.connect(self._choose_import)
        worker.failed.connect(self._import_error)
        self._start_worker(worker)

    @Slot(str)
    def _import_error(self, msg):
        self._busy(self.sender().mode, False)
        MessageBox.warning(self, "导入失败，未替换原输入", msg)

    @Slot(object)
    def _choose_import(self, result):
        from functools import partial

        mode = self.sender().mode
        stamp, samples = result
        dlg = ImportDialog(
            self, samples, mode, self.registry.import_aliases(self.config["app"].get("sn_aliases", {}))
        )
        if not dlg.exec():
            self._busy(mode, False)
            return
        worker = Worker(partial(intake.read_confirmed, dlg.sample, stamp))
        worker.mode = mode
        worker.options = dlg.header.isChecked(), dlg.columns.currentIndex()
        worker.finished_ok.connect(self._import_ready)
        worker.failed.connect(self._import_error)
        self._start_worker(worker)

    @Slot(object)
    def _import_ready(self, sheet):
        worker = self.sender()
        mode = worker.mode
        header, col = worker.options
        src = intake.extract(sheet, header, col)
        self._busy(mode, False)
        if not src.codes:
            details = "\n".join(f"第{n}行 {why}" for n, _, _, why in src.skipped[:6])
            MessageBox.warning(self, "未替换原输入", "所选列没有可用数据。\n" + details)
            return
        self._invalidate(mode)
        if mode == "custom":
            self.custom_codes.clear()
            self._custom_loaded_table = None
            self._custom_file = sheet, header, col
            self._on_custom_load()
        else:
            editor = getattr(self, mode + "_codes")
            editor.setPlainText("\n".join(src.codes))
            self._sources[mode] = src
            if mode == "multi":
                detected = detect_code_type_by_header(
                    [sheet.headers(header)[col]],
                    self.registry.import_aliases(self.config["app"].get("sn_aliases")),
                )
                self._multi_forced_type = detected[1] if detected else None
        details = "\n".join(f"第{n}行 {why}" for n, _, state, why in src.skipped[:8])
        msg = src.summary() + "\n" + details
        self._log(getattr(self, mode + "_log"), msg)
        (MessageBox.warning if src.skipped or src.notes else MessageBox.information)(
            self, "导入核对", msg + "\n输入去重选项在开始查询时生效。"
        )

    def _input(self, mode):
        src = self._sources.get(mode)
        if mode == "custom" and self._custom_file and self.custom_lookup_combo.currentData() is not None:
            sheet, header, _ = self._custom_file
            src = intake.extract(sheet, header, self.custom_lookup_combo.currentData())
        if src is None:
            src = intake.manual_source(getattr(self, mode + "_codes").toPlainText())
        if getattr(self, mode + "_dedup").isChecked():
            src = intake.deduplicate(src)
        self._log(getattr(self, mode + "_log"), src.summary())
        if mode == "custom" and src.skipped:
            self._log(self.custom_log, "跳过的来源行会记入导出核对清单。")
        return src

    def _launch(self, worker, mode, src, module):
        self._invalidate(mode)
        self.results[mode].begin()
        worker.source = src
        worker.mode = mode
        worker.project = active(self.config)["name"]
        worker.module = module
        worker.metrics_folder = self.output_dir / "性能日志"
        self._busy(mode, True)
        worker.finished.connect(self._query_finished)
        self._start_worker(worker)

    @Slot()
    def _query_finished(self):
        self._busy(self.sender().mode, False)

    def _audit_log(self, mode, result):
        counts = result["counts"]
        lines = ["核对结果  " + "  ".join(f"{k} {v:,}" for k, v in counts.items())]
        if mode == "mt":
            lines.append("按各表输入累计统计")
        examples = result.get("examples", [])
        if result.get("metric_note"):
            lines.append(result["metric_note"])
        if mode == "custom":
            lines.extend(result.get("diagnostics", []))
        missing = [
            f"{p.get('name', '')} 缺列或不可见，已留空 " + "、".join(p["missing"])
            for p in result.get("tables", [result])
            if p.get("missing")
        ]
        lines.extend(missing)
        lines.extend(examples)
        lines.append("导出时会在同一目录写入完整核对 CSV，含原输入码及来源行号。")
        log = getattr(self, mode + "_log")
        self._log(log, "\n".join(lines))
        if (
            missing
            or any(counts[k] for k in ("关联冲突", "查询失败", "格式异常", "命中有提示", "部分命中"))
            or (counts and set(counts) == {"未命中"})
        ):
            MessageBox.warning(
                self, "查询完成，有记录需复核", "\n".join([lines[0], *missing, *examples[:2], lines[-1]])
            )

    def _schema(self):
        if not self._ready("schema"):
            return
        self.schema_btn.setEnabled(False)
        path = self.output_dir / ("结构核对_" + _ts() + ".csv")
        worker = Worker(
            make_schema_task(
                self.config["connection"], self.config["app"]["query_timeout"], self.registry, path
            )
        )
        worker.finished_ok.connect(self._schema_done)
        worker.failed.connect(self._schema_error)
        self._start_worker(worker)

    @Slot(object)
    def _schema_done(self, result):
        self.schema_btn.setEnabled(True)
        path, data = result
        (MessageBox.warning if data else MessageBox.information)(
            self,
            "结构核对",
            f"已核对 {len(self.registry.tables)} 张 dbo 表的注册字段名和 TestTime 类型。\n"
            f"差异 {len(data)} 项。目录不可见也可能是权限不足。\n{path}",
        )

    @Slot(str)
    def _schema_error(self, msg):
        self.schema_btn.setEnabled(True)
        MessageBox.warning(self, "结构核对未完成", msg)

    # ---------------- 多表查找 ----------------
    def _filter_mt_tables(self, text: str) -> None:
        for i in range(self.mt_table_list.count()):
            item = self.mt_table_list.item(i)
            item.setHidden(text.lower() not in item.text().lower())

    def _set_mt_tables(self, checked: bool) -> None:
        if "mt" in self._busy_modes:
            return
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.mt_table_list.count()):
            self.mt_table_list.item(i).setCheckState(state)

    def _mt_selected_tables(self) -> list[str]:
        names = []
        for i in range(self.mt_table_list.count()):
            item = self.mt_table_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                names.append(item.text())
        return names

    def _on_mt_format_changed(self, fmt: str) -> None:
        if fmt == "csv":
            self.mt_same_file.setChecked(False)
            self.mt_same_file.setEnabled(False)
        else:
            self.mt_same_file.setEnabled(True)

    def _on_mt_import(self):
        self._begin_import("mt")

    def _on_mt_query(self) -> None:
        if not self._ready("mt"):
            return
        table_names = self._mt_selected_tables()
        if not table_names:
            MessageBox.warning(self, "提示", "请至少勾选一张要查询的数据表。")
            return
        src = self._input("mt")
        codes = src.codes
        if not codes:
            MessageBox.warning(self, "提示", "请先输入或导入查找码。")
            return
        include_all = self.mt_include_all.isChecked()
        keep_latest = self.mt_keep_latest.isChecked()
        conn = self.config["connection"]
        timeout = int(self.config["app"].get("query_timeout", 600))

        self.mt_query_btn.setEnabled(False)
        self.mt_export_btn.setEnabled(False)
        self.mt_progress.setRange(0, len(codes))
        self.mt_progress.setValue(0)
        self.mt_progress.setFormat("正在连接数据库…")
        self.mt_progress.setVisible(True)
        self._log(self.mt_log, f"开始多表查找：{len(table_names)} 张表，{len(codes)} 个码……")

        worker = Worker(
            make_multi_table_task(
                conn,
                timeout,
                self.registry,
                table_names,
                codes,
                include_all,
                keep_latest,
                date_epoch=self._date_epoch(),
                parallel=self.mt_parallel.currentIndex() + 1,
            )
        )
        worker.progress.connect(self._on_mt_progress)
        worker.finished_ok.connect(self._on_mt_done)
        worker.failed.connect(self._on_mt_failed)
        self._launch(worker, "mt", src, "多表查找")

    def _on_mt_progress(self, cur: int, total: int, msg: str) -> None:
        if total <= 0:
            self.mt_progress.setRange(0, 0)
            self.mt_progress.setFormat(msg)
        else:
            self.mt_progress.setRange(0, total)
            self.mt_progress.setValue(cur)
            self.mt_progress.setFormat(f"{msg}（{cur:,}/{total:,}）")

    def _on_mt_done(self, result: dict) -> None:
        self.mt_query_btn.setEnabled(True)
        self.mt_progress.setVisible(False)
        self._mt_result = result
        self._audit_log("mt", result)
        tables = result["tables"]

        self.mt_preview_combo.blockSignals(True)
        self.mt_preview_combo.clear()
        for t in tables:
            self.mt_preview_combo.addItem(t["name"])
        if tables:
            self.mt_preview_combo.setCurrentIndex(0)
        self.mt_preview_combo.blockSignals(False)

        self._log(self.mt_log, f"查询完成：共 {len(result['codes'])} 个码，{len(tables)} 张表。")
        for t in tables:
            self._log(self.mt_log, f"  {t['name']}：{len(t['rows'])} 行")
        for detail in result.get("diagnostics", []):
            self._log(self.mt_log, detail)
        self._log_query_speed(
            self.mt_log, result["queried_count"], result["elapsed_seconds"], "各表已查不同 SN 合计"
        )

        self.mt_export_btn.setEnabled(bool(tables))
        if tables:
            self._on_mt_preview_changed(0)

    def _on_mt_failed(self, msg: str) -> None:
        self.mt_query_btn.setEnabled(True)
        self.mt_progress.setVisible(False)
        self.results["mt"].stopped("查询失败")
        self._log(self.mt_log, f"查询出错：{msg}")
        MessageBox.critical(self, "查询失败", msg)

    def _on_mt_preview_changed(self, _index: int) -> None:
        if not self._mt_result or _index < 0:
            return
        t = self._mt_result["tables"][_index]
        self._fill_table(self.mt_table, t["headers"], t["rows"], log=self.mt_log)

    def _on_mt_export(self) -> None:
        if not self._mt_result:
            return
        tables = self._mt_result["tables"]
        if not tables:
            MessageBox.warning(self, "提示", "没有可导出的数据。")
            return
        fmt = self.mt_format.currentText()
        ts = _ts()
        same_file = (fmt == "xlsx") and self.mt_same_file.isChecked()

        if same_file:
            default = str(self.output_dir / f"多表查找_{ts}.xlsx")
            path, _ = QFileDialog.getSaveFileName(self, "导出结果", default, "Excel 文件 (*.xlsx)")
            if not path:
                return
            target = Path(self._ensure_suffix(path, ".xlsx"))
            jobs = [(target, [(t["name"], t["headers"], t["rows"]) for t in tables])]
        else:
            folder = QFileDialog.getExistingDirectory(self, "选择保存文件夹", str(self.output_dir))
            if not folder:
                return
            target = Path(folder)
            jobs = [
                (
                    target / f"{exporter.safe_filename(t['name'])}_{ts}.{fmt}",
                    [(t["name"], t["headers"], t["rows"])],
                )
                for t in tables
            ]

        self._start_export(jobs, fmt, target, self.mt_export_btn, self.mt_query_btn, self.mt_log)

    # ---------------- 设置 ----------------
    def _lock_projects(self, locked):
        for widget in (self.settings_btn, self.project_btn, self.project_combo):
            widget.setEnabled(not locked)

    def _can_change(self):
        return not (self._configuration_open or self._workers or self._busy_modes)

    def _choose_project(self, index):
        pid = self.project_combo.itemData(index)
        self.project_combo.setCurrentIndex(self.project_combo.findData(self.config["active_project"]))
        if not self._can_change() or pid == self.config["active_project"]:
            return
        cfg = deepcopy(self.config)
        if pid is None:
            if not self._authorize_project():
                return
            name, ok = QInputDialog.getText(self, "新增项目", "项目名称（新项目使用空白连接和表结构）")
            if not ok:
                return
            project = new_project(name.strip())
            cfg["projects"].append(project)
            pid = project["id"]
        cfg["active_project"] = pid
        self._apply_config(cfg)

    def _apply_config(self, cfg):
        if not self._can_change():
            return False
        try:
            cfg = normalize(cfg)
            reg = Registry(active(cfg))
            if cfg == self.config:
                return True
            if (
                self._sources
                or self._custom_file
                or self.sn_filter.text()
                or any(
                    getattr(self, "_" + m + "_result") is not None
                    or (m != "time" and not getattr(self, m + "_codes").document().isEmpty())
                    for m in ("time", "mt", "bin", "multi", "custom")
                )
            ):
                if (
                    MessageBox.question(
                        self,
                        "确认变更项目配置",
                        "将清空全部页面的输入、导入文件、预览、日志和未导出的结果。已保存的文件不受影响。继续吗？",
                    )
                    != MessageBox.Yes
                ):
                    return False
            save_config(cfg, self.config_path)
        except Exception as exc:
            MessageBox.warning(self, "未更改当前项目", str(exc))
            return False
        index = self.tabs.currentIndex()
        old = self.takeCentralWidget()
        old.setEnabled(False)
        old.deleteLater()
        self.config, self.registry = cfg, reg
        self._workspace()
        self.tabs.setCurrentIndex(index)
        self._fit_workspace()
        return True

    def _authorize_project(self):
        if not self._can_change():
            return False
        self._configuration_open = True
        try:
            return authorize(self, project=True)
        finally:
            self._configuration_open = False

    def _edit_project(self):
        if not self._authorize_project():
            return
        from .projects import ProjectDialog

        self._configure(ProjectDialog)

    def _open_settings(self):
        self._configure(SettingsDialog)

    def _configure(self, dialog):
        if not self._can_change():
            return
        self._configuration_open = True
        dlg = None
        try:
            dlg = dialog(self.config, self)
            if not dlg.exec():
                return
            cfg = dlg.result_config()
        finally:
            self._configuration_open = False
            if dlg is not None:
                dlg.deleteLater()
        if self._apply_config(cfg):
            MessageBox.information(self, "设置", "已保存当前项目配置。")

    def _project_issue(self, mode):
        if not self.registry.tables:
            return "当前项目尚无表结构，请在「项目配置」中导入结构包，查询暂未开放。"
        c = self.config["connection"]
        if not c.get("server", "").strip() or not c.get("database", "").strip():
            return "请在「连接设置」中填写当前项目的服务器和数据库名。"
        if mode in ("multi", "bin") and not self.registry.links:
            return "当前项目尚未配置主关联，请核对表结构包。"
        if mode == "multi" and not self.registry.labels:
            return "请在「项目配置」中启用已映射的码型。"
        if mode == "bin":
            if not any(self.registry.codes.rules[k]["length"] for k in ("Bracket_SN", "CS_SN")):
                return "请先启用 Bracket_SN 或 CS_SN 识别规则。"
            if not self.registry.bin_mapping["steps"] and not self.registry.key_selection():
                return "请在「项目配置」中选择 12 项关键字段或导入完整分Bin映射。"
        return ""

    def _ready(self, mode):
        problem = self._project_issue(mode)
        if not problem and mode == "bin":
            try:
                self.registry.bin_steps(self.bin_key_only.isChecked())
            except ValueError as exc:
                problem = str(exc)
        if problem:
            MessageBox.warning(self, "当前项目暂不可查询", problem)
            return False
        return not self._configuration_open

    # ---------------- 分Bin查询 ----------------
    def _on_bin_import(self):
        self._begin_import("bin")

    def _on_bin_query(self) -> None:
        if not self._ready("bin"):
            return
        src = self._input("bin")
        codes = src.codes
        if not codes:
            MessageBox.warning(self, "提示", "请先输入至少一个 SN 码。")
            return
        self._start_bin_worker(codes, src)

    def _start_bin_worker(self, codes: list[str], src) -> None:
        include_code = self.bin_include_code.isChecked()
        key_only = self.bin_key_only.isChecked()
        module = "关键分Bin信息" if key_only else "分Bin信息"
        if key_only and self.registry.provisional:
            self._log(self.bin_log, "项目二外侧弧轨厚度暂按 12 月列名读取，不从另外四列补值。")
        conn = self.config["connection"]
        timeout = int(self.config["app"].get("query_timeout", 600))
        self.bin_query_btn.setEnabled(False)
        self.bin_export_btn.setEnabled(False)
        self.bin_progress.setVisible(True)
        self.bin_progress.setRange(0, len(codes))
        self._log(
            self.bin_log,
            f"开始查询{module}，共 {len(codes)} 个码，{len(self.registry.bin_headers(False, key_only))} 个业务字段。",
        )

        worker = Worker(
            make_bin_task(
                conn, timeout, self.registry, codes, include_code, self._date_epoch(), key_only=key_only
            )
        )
        worker.progress.connect(self._on_bin_progress)
        worker.finished_ok.connect(self._on_bin_done)
        worker.failed.connect(self._on_bin_failed)
        self._launch(worker, "bin", src, module)

    def _on_bin_progress(self, cur: int, total: int, msg: str) -> None:
        self.bin_progress.setRange(0, max(1, total))
        self.bin_progress.setValue(cur)
        self.bin_progress.setFormat(f"{msg}（{cur}/{total}）")

    def _on_bin_done(self, result: dict) -> None:
        self.bin_query_btn.setEnabled(True)
        self.bin_progress.setVisible(False)
        self._bin_result = result
        self._fill_table(self.bin_table, result["headers"], result["rows"], log=self.bin_log)
        self._audit_log("bin", result)
        for detail in result.get("diagnostics", []):
            self._log(self.bin_log, detail)
        self._log_query_speed(self.bin_log, len(result["rows"]), result["elapsed_seconds"], "输入码")
        self.bin_export_btn.setEnabled(True)

    def _on_bin_failed(self, msg: str) -> None:
        self.bin_query_btn.setEnabled(True)
        self.bin_progress.setVisible(False)
        self.results["bin"].stopped("查询失败")
        self._log(self.bin_log, f"查询出错：{msg}")
        MessageBox.critical(self, "查询失败", msg)

    def _on_bin_export(self) -> None:
        if not self._bin_result:
            return
        fmt = self.bin_format.currentText()
        headers = self._bin_result["headers"]
        rows = self._bin_result["rows"]
        label = self._bin_result["module"]
        default = str(self.output_dir / f"{label}_{_ts()}.{fmt}")
        file_filter = "Excel 文件 (*.xlsx)" if fmt == "xlsx" else "CSV 文件 (*.csv)"
        path, _ = QFileDialog.getSaveFileName(self, "导出汇总文件", default, file_filter)
        if not path:
            return
        target = Path(self._ensure_suffix(path, f".{fmt}"))
        self._start_export(
            [(target, [(label, headers, rows)])],
            fmt,
            target,
            self.bin_export_btn,
            self.bin_query_btn,
            self.bin_log,
        )

    # ---------------- 多码转换 ----------------
    def _set_multi_categories(self, checked: bool) -> None:
        if "multi" in self._busy_modes:
            return
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.multi_category_list.count()):
            self.multi_category_list.item(i).setCheckState(state)

    def _selected_multi_categories(self) -> list[str]:
        keys = []
        for i in range(self.multi_category_list.count()):
            item = self.multi_category_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                keys.append(item.data(Qt.ItemDataRole.UserRole))
        return keys

    def _on_multi_codes_edited(self) -> None:
        self._multi_forced_type = None

    def _on_multi_import(self):
        self._begin_import("multi")

    def _on_multi_query(self) -> None:
        if not self._ready("multi"):
            return
        src = self._input("multi")
        codes = src.codes
        if not codes:
            MessageBox.warning(self, "提示", "请先输入或导入至少一个码。")
            return
        selected_categories = self._selected_multi_categories()
        if not selected_categories:
            MessageBox.warning(self, "提示", "请至少勾选一类要查询的码。")
            return
        conn = self.config["connection"]
        timeout = int(self.config["app"].get("query_timeout", 600))
        forced_type = self._multi_forced_type
        include_input = self.multi_include_input.isChecked()
        self.multi_query_btn.setEnabled(False)
        self.multi_export_btn.setEnabled(False)
        self.multi_progress.setVisible(True)
        self.multi_progress.setRange(0, len(codes))
        self._log(self.multi_log, f"开始多码转换，共 {len(codes)} 个码……")

        worker = Worker(
            make_multi_code_task(
                conn,
                timeout,
                codes,
                selected_categories,
                forced_type,
                include_input,
                registry=self.registry,
            )
        )
        worker.progress.connect(self._on_multi_progress)
        worker.finished_ok.connect(self._on_multi_done)
        worker.failed.connect(self._on_multi_failed)
        self._launch(worker, "multi", src, "多码转换")

    def _on_multi_progress(self, cur: int, total: int, msg: str) -> None:
        self.multi_progress.setRange(0, max(1, total))
        self.multi_progress.setValue(cur)
        self.multi_progress.setFormat(f"{msg}（{cur}/{total}）")

    def _on_multi_done(self, result: dict) -> None:
        self.multi_query_btn.setEnabled(True)
        self.multi_progress.setVisible(False)
        self._multi_result = result
        self._fill_table(self.multi_table, result["headers"], result["rows"], log=self.multi_log)
        self._audit_log("multi", result)
        self._log_query_speed(self.multi_log, len(result["rows"]), result["elapsed_seconds"], "输入码")
        self.multi_export_btn.setEnabled(True)

    def _on_multi_failed(self, msg: str) -> None:
        self.multi_query_btn.setEnabled(True)
        self.multi_progress.setVisible(False)
        self.results["multi"].stopped("转换失败")
        self._log(self.multi_log, f"转换出错：{msg}")
        MessageBox.critical(self, "转换失败", msg)

    def _on_multi_export(self) -> None:
        if not self._multi_result:
            return
        fmt = self.multi_format.currentText()
        headers = self._multi_result["headers"]
        rows = self._multi_result["rows"]
        default = str(self.output_dir / f"多码转换_{_ts()}.{fmt}")
        file_filter = "Excel 文件 (*.xlsx)" if fmt == "xlsx" else "CSV 文件 (*.csv)"
        path, _ = QFileDialog.getSaveFileName(self, "导出结果", default, file_filter)
        if not path:
            return
        target = Path(self._ensure_suffix(path, f".{fmt}"))
        self._start_export(
            [(target, [("多码转换", headers, rows)])],
            fmt,
            target,
            self.multi_export_btn,
            self.multi_query_btn,
            self.multi_log,
        )

    # ---------------- 自定义查询 ----------------
    def _custom_fields(self) -> list[str]:
        table = self.registry.get_table(self.custom_table_combo.currentText())
        return self.registry.useful_fields(table, True) if table else []

    def _on_custom_import(self):
        self._begin_import("custom")

    def _filter_custom_output(self, text: str) -> None:
        t = text.lower()
        for i in range(self.custom_output_list.count()):
            item = self.custom_output_list.item(i)
            item.setHidden(t not in item.text().lower())

    def _on_custom_load(self) -> None:
        table_name = self.custom_table_combo.currentText()
        fields = self._custom_fields()
        if not fields:
            MessageBox.warning(self, "提示", "请先选择数据表。")
            return

        # 查找字段：导入文件的标题列（若有导入文件）
        self._invalidate("custom")
        existing = self.custom_lookup_combo.currentData()
        is_manual = (
            self.custom_lookup_combo.currentText() == "手动输入" and self._custom_loaded_table is not None
        )
        self.custom_lookup_combo.blockSignals(True)
        self.custom_lookup_combo.clear()
        if self._custom_file is not None:
            sheet, header, col = self._custom_file
            for i, h in enumerate(sheet.headers(header)):
                self.custom_lookup_combo.addItem(f"第{i + 1}列  {h[:75]}", i)
            self.custom_lookup_combo.setCurrentIndex(
                existing if self._custom_loaded_table is not None and existing is not None else col
            )
        self.custom_lookup_combo.addItem("手动输入", None)
        if is_manual:
            self.custom_lookup_combo.setCurrentIndex(self.custom_lookup_combo.count() - 1)
        self.custom_lookup_combo.blockSignals(False)
        self.custom_codes.setReadOnly(self.custom_lookup_combo.currentData() is not None)

        # 映射字段：数据表字段（可编辑 + 自动补全搜索）
        self.custom_map_combo.blockSignals(True)
        self.custom_map_combo.clear()
        self.custom_map_combo.addItems(fields)
        self.custom_map_combo.blockSignals(False)
        self.custom_map_combo.setEditable(True)
        completer = self.custom_map_combo.completer()
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.custom_map_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)

        # 查询字段勾选列表
        self.custom_output_list.clear()
        for f in fields:
            item = QListWidgetItem(f)
            item.setToolTip(f)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.custom_output_list.addItem(item)
        self.custom_output_filter.clear()
        self._custom_loaded_table = table_name
        self._custom_source_preview()
        self.custom_map_combo.setToolTip(self.custom_map_combo.currentText())
        self.custom_lookup_combo.setToolTip(self.custom_lookup_combo.currentText())

        self._log(self.custom_log, f"已加载 {table_name} 的 {len(fields)} 个字段。")

    def _on_custom_query(self) -> None:
        if not self._ready("custom"):
            return
        table_name = self.custom_table_combo.currentText()
        if table_name != self._custom_loaded_table:
            MessageBox.warning(self, "提示", "请为当前数据表和导入文件重新加载列配置。")
            return
        map_field = self.custom_map_combo.currentText().strip()
        if not map_field:
            MessageBox.warning(self, "提示", "请先点击「重新加载」并选择映射字段。")
            return
        fields = self._custom_fields()
        if map_field not in fields:
            MessageBox.warning(
                self, "提示", f"映射字段“{map_field}”不是该表的有效字段，请从下拉列表中选择。"
            )
            return
        output_fields: list[str] = []
        for i in range(self.custom_output_list.count()):
            item = self.custom_output_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                output_fields.append(item.text())
        if not output_fields:
            MessageBox.warning(self, "提示", "请至少勾选一个要查询的字段。")
            return

        src = self._input("custom")
        codes = src.codes
        if not codes:
            MessageBox.warning(self, "提示", "当前来源没有可用数据，请核对查找字段或选择手动输入。")
            return
        keep_latest = self.custom_keep_latest.isChecked()
        conn = self.config["connection"]
        timeout = int(self.config["app"].get("query_timeout", 600))
        self._custom_cancel_event = threading.Event()

        self.custom_query_btn.setEnabled(False)
        self.custom_export_btn.setEnabled(False)
        self.custom_cancel_btn.setVisible(True)
        self.custom_progress.setVisible(True)
        self.custom_progress.setRange(0, len(codes))
        self._log(self.custom_log, f"开始自定义查询：{table_name}，共 {len(codes)} 个码……")

        worker = Worker(
            make_custom_query_task(
                conn,
                timeout,
                table_name,
                map_field,
                output_fields,
                codes,
                keep_latest,
                cancel_event=self._custom_cancel_event,
                date_epoch=self._date_epoch(),
            )
        )
        worker.progress.connect(self._on_custom_progress)
        worker.finished_ok.connect(self._on_custom_done)
        worker.failed.connect(self._on_custom_failed)
        worker.cancelled.connect(self._on_custom_cancelled)
        self._launch(worker, "custom", src, table_name + "." + map_field)

    def _on_custom_progress(self, cur: int, total: int, msg: str) -> None:
        if total <= 0:
            self.custom_progress.setRange(0, 0)
            self._log(self.custom_log, msg)
        else:
            self.custom_progress.setRange(0, total)
            self.custom_progress.setValue(cur)
            self.custom_progress.setFormat(f"{msg}（{cur}/{total}）")

    def _on_custom_done(self, result: dict) -> None:
        self.custom_query_btn.setEnabled(True)
        self.custom_cancel_btn.setVisible(False)
        self.custom_progress.setVisible(False)
        self._custom_result = result
        self._fill_table(self.custom_table, result["headers"], result["rows"], log=self.custom_log)
        self._audit_log("custom", result)
        self._log_query_speed(self.custom_log, result["input_count"], result["elapsed_seconds"], "输入码")
        self.custom_export_btn.setEnabled(True)

    def _on_custom_failed(self, msg: str) -> None:
        self.custom_query_btn.setEnabled(True)
        self.custom_cancel_btn.setVisible(False)
        self.custom_progress.setVisible(False)
        self.results["custom"].stopped("查询失败")
        self._log(self.custom_log, f"查询出错：{msg}")
        MessageBox.critical(self, "查询失败", msg)

    def _on_custom_cancel(self) -> None:
        if self._custom_cancel_event is not None:
            self._custom_cancel_event.set()
        self._log(self.custom_log, "正在取消查询…")

    def _on_custom_cancelled(self) -> None:
        self.custom_query_btn.setEnabled(True)
        self.custom_cancel_btn.setVisible(False)
        self.custom_progress.setVisible(False)
        self.results["custom"].stopped("查询已取消")
        self._log(self.custom_log, "查询已取消。")

    def _on_custom_export(self) -> None:
        if not self._custom_result:
            return
        headers = self._custom_result["headers"]
        rows = self._custom_result["rows"]
        default = str(self.output_dir / f"自定义查询_{_ts()}.xlsx")
        path, selected_filter = QFileDialog.getSaveFileName(
            self, "导出结果", default, "Excel 文件 (*.xlsx);;CSV 文件 (*.csv)"
        )
        if not path:
            return
        existing_suffix = Path(path).suffix.lower()
        suffix = ".csv" if existing_suffix == ".csv" or "*.csv" in selected_filter else ".xlsx"
        if suffix == ".csv" and existing_suffix == ".xlsx":
            target = Path(path).with_suffix(suffix)
        else:
            target = Path(self._ensure_suffix(path, suffix))
        self._start_export(
            [(target, [("自定义查询", headers, rows)])],
            suffix[1:],
            target,
            self.custom_export_btn,
            self.custom_query_btn,
            self.custom_log,
        )

    # ---------------- 时间范围查询 ----------------
    def _selected_tables(self) -> list[str]:
        names = []
        for i in range(self.table_list.count()):
            item = self.table_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                names.append(item.text())
        return names

    def _on_time_query(self) -> None:
        if not self._ready("time"):
            return
        tables = self._selected_tables()
        if not tables:
            MessageBox.warning(self, "提示", "请先勾选要查询的数据表。")
            return
        start = self.time_start.dateTime().toPython()
        end = self.time_end.dateTime().toPython()
        try:
            start, end = time_bounds(start, end, self.include_end.isChecked())
        except ValueError as exc:
            MessageBox.warning(self, "提示", str(exc))
            return
        sn_filter = self.sn_filter.text().strip() or None
        include_all = self.time_include_all.isChecked()
        max_rows = int(self.config["app"].get("max_rows", 0))
        conn = self.config["connection"]
        timeout = int(self.config["app"].get("query_timeout", 600))
        save_dir = self._time_save_dir_for_run()
        self._time_save_dir_current = save_dir
        self._invalidate("time")
        if self.registry.m2590 and self.registry.links["master"] in tables:
            self._log(
                self.time_log,
                "项目二支架绑码样例的 TestTime 全为空。时间查询不包含空时间记录，如需按码核对请使用多表查找。",
            )
        self._log(self.time_log, f"实际时间范围  {start} ≤ TestTime < {end}")
        save_format = self.time_format.currentText()

        self.results["time"].begin()
        self._time_busy(True)
        self.time_query_btn.setEnabled(False)
        self.time_export_btn.setEnabled(False)
        self.time_progress.setVisible(True)
        self.time_progress.setRange(0, max(1, len(tables)))
        self.time_progress.setValue(0)
        self._log(
            self.time_log,
            f"开始时间范围查询：{len(tables)} 张表，逐表保存到：{save_dir}（{save_format}）",
        )

        worker = Worker(
            make_time_task(
                conn,
                timeout,
                self.registry,
                tables,
                start,
                end,
                sn_filter,
                include_all,
                max_rows,
                self._date_epoch(),
                save_dir=str(save_dir),
                save_format=save_format,
                project=active(self.config)["name"],
            )
        )
        worker.mode = "time"
        worker.module = "时间范围"
        worker.metrics_folder = save_dir / "性能日志"
        worker.progress.connect(self._on_time_progress)
        worker.finished_ok.connect(self._on_time_done)
        worker.failed.connect(self._on_time_failed)
        self._start_worker(worker)

    def _time_busy(self, active):
        for control in (
            self.ranges,
            self.time_start,
            self.time_end,
            self.include_end,
            self.time_include_all,
            self.sn_filter,
            self.table_list,
            self.time_format,
        ):
            control.setEnabled(not active)
        if active:
            self._busy_modes.add("time")
        else:
            self._busy_modes.discard("time")

    def _on_time_progress(self, cur: int, total: int, msg: str) -> None:
        if total <= 0:
            self.time_progress.setRange(0, 0)
            self.time_progress.setFormat(msg)
        else:
            self.time_progress.setRange(0, total)
            self.time_progress.setValue(cur)
            self.time_progress.setFormat(f"{msg}（{cur}/{total}）")

    def _on_time_done(self, result: dict) -> None:
        self._time_busy(False)
        self.time_query_btn.setEnabled(True)
        self.time_progress.setVisible(False)
        self._time_result = result
        if result.get("metric_note"):
            self._log(self.time_log, result["metric_note"])
        self.preview_combo.blockSignals(True)
        self.preview_combo.clear()
        for t in result["tables"]:
            suffix = "（已截断到上限）" if t.get("truncated") else ""
            self.preview_combo.addItem(f"{t['name']} — {len(t['rows'])} 行{suffix}", t["name"])
        if result["tables"]:
            self.preview_combo.setCurrentIndex(0)
        self.preview_combo.blockSignals(False)
        self.preview_combo.setToolTip(self.preview_combo.currentText())

        for t in result["tables"]:
            msg = f"  {t['name']}  {len(t['rows'])} 行"
            if t.get("truncated"):
                msg += "（超过行数上限，已截断）"
            if t.get("missing"):
                msg += "  缺列或不可见，已留空 " + "、".join(t["missing"])
            if t.get("blank_sn"):
                msg += f"  已保留 {t['blank_sn']} 行空 SN"
            self._log(self.time_log, msg)
            dropped = t.get("dropped") or []
            if dropped:
                self._log(
                    self.time_log, f"     已剔除全空字段（{len(dropped)} 个）：{', '.join(dropped)}"
                )
        for err in result["errors"]:
            self._log(self.time_log, f"  ✗ {err['table']}: {err['error']}")
        saved_count = sum(t.get("saved", False) for t in result["tables"])
        if saved_count:
            self._log(
                self.time_log,
                f"已保存 {saved_count} 张表到：{self._time_save_dir_current or self._time_save_dir()}",
            )
        if result.get("partial"):
            self._log(self.time_log, "部分完成，有缺列、截断或错误。")
            MessageBox.warning(
                self, "部分完成", "有缺列、查询或保存失败，或超过行数上限。请查看批次核对清单和日志。"
            )
        else:
            self._log(self.time_log, "全部完成。批次核对.csv 已保存。")
        self._log_query_speed(
            self.time_log,
            sum(len(t["rows"]) for t in result["tables"]),
            result["elapsed_seconds"],
            "返回的数据行",
        )
        self.time_export_btn.setEnabled(bool(result["tables"]))
        if result["tables"]:
            self._on_preview_changed()
        else:
            self._fill_time_table([], [])

    def _on_time_failed(self, msg: str) -> None:
        self._time_busy(False)
        self.time_query_btn.setEnabled(True)
        self.time_progress.setVisible(False)
        self.results["time"].stopped("查询失败")
        self._log(self.time_log, f"查询出错：{msg}")
        MessageBox.critical(self, "查询失败", msg)

    def _on_preview_changed(self) -> None:
        if not self._time_result:
            return
        name = self.preview_combo.currentData()
        if not name:
            return
        for t in self._time_result["tables"]:
            if t["name"] == name:
                self._fill_time_table(t["headers"], t["rows"])
                break

    def _fill_time_table(self, headers: list[str], rows: list[list]) -> None:
        self.time_table.reset_data(headers, rows[:PREVIEW_ROW_CAP])

    def _on_time_export(self) -> None:
        if not self._time_result:
            return
        tables = self._time_result["tables"]
        fmt = self.time_format.currentText()
        ts = _ts()
        if fmt == "xlsx" and len(tables) == 1:
            t = tables[0]
            default = str(self.output_dir / f"{exporter.safe_filename(t['name'])}_{ts}.xlsx")
            path, _ = QFileDialog.getSaveFileName(self, "导出结果", default, "Excel 文件 (*.xlsx)")
            if not path:
                return
            target = Path(self._ensure_suffix(path, ".xlsx"))
            jobs = [(target, [(t["name"], t["headers"], t["rows"])])]
        else:
            folder = QFileDialog.getExistingDirectory(self, "选择保存文件夹", str(self.output_dir))
            if not folder:
                return
            target = Path(folder)
            name_suffix = f"_{ts}.{fmt}"
            jobs = [
                (
                    target / f"{exporter.safe_filename(t['name'])}{name_suffix}",
                    [(t["name"], t["headers"], t["rows"])],
                )
                for t in tables
            ]
        self._start_export(jobs, fmt, target, self.time_export_btn, self.time_query_btn, self.time_log)

    def closeEvent(self, event) -> None:  # noqa: N802
        if any(worker.isRunning() for worker in self._workers):
            event.ignore()
            MessageBox.information(self, "任务进行中", "请等待当前查询、导入或导出完成后再关闭程序。")
            return
        super().closeEvent(event)
