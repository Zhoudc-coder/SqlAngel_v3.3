# -*- coding: utf-8 -*-
"""入口：单实例锁 + QApplication + MainWindow。

config.json 与程序同目录；不存在时用默认值生成。
data/ 目录（tables.json、bin_mapping.json）与程序同目录，需一并打包。
"""

from __future__ import annotations

import sys
from pathlib import Path


def _resolve_dirs() -> tuple[Path, Path]:
    if getattr(sys, "frozen", False):
        program_dir = Path(sys.executable).resolve().parent
    else:
        program_dir = Path(__file__).resolve().parent
    return program_dir, program_dir / "data"


def main() -> int:
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication
    from gui.messages import MessageBox

    program_dir, _ = _resolve_dirs()
    config_path = program_dir / "config.json"

    app = QApplication(sys.argv)
    app.setApplicationName("SqlAngel")
    app.setApplicationDisplayName("SqlAngel")
    app.setApplicationVersion("3.3")

    from gui.style import apply_theme

    apply_theme(app)

    work_root = program_dir
    lock = QLockFile(str(work_root / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        MessageBox.warning(None, "已有一个实例", "已有一个实例在运行，请先关闭。")
        return 1

    try:
        from gui.access import authorize

        if not authorize():
            return 0
        return _workspace(app, program_dir, config_path)
    finally:
        lock.unlock()


def _workspace(app, program_dir, config_path):
    from gui.messages import MessageBox
    from config.defaults import build_default_config
    from config.schema import load_config, save_config

    try:
        if not config_path.exists():
            save_config(build_default_config(), config_path)
        config = load_config(config_path)
    except Exception as exc:
        MessageBox.critical(None, "启动失败", f"配置文件加载失败：\n{exc}")
        return 1

    output_dir = Path(config["app"].get("output_dir") or (program_dir / "output"))
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        MessageBox.critical(None, "启动失败", f"无法创建导出目录 {output_dir}：\n{exc}")
        return 1

    from core.registry import Registry
    from config.projects import active

    try:
        registry = Registry(active(config))
    except Exception as exc:  # noqa: BLE001
        MessageBox.critical(None, "启动失败", f"数据资产加载失败：\n{exc}")
        return 1

    from gui.main_window import MainWindow

    window = MainWindow(config, config_path, output_dir, registry)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
