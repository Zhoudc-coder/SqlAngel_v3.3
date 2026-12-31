"""统一的桌面控件样式，资源随 data 目录打包。"""

from pathlib import Path
import sys

assets = (Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "data" / "ui").as_posix()
APP_QSS = """
QWidget {font-family:"Segoe UI","Microsoft YaHei UI","PingFang SC","Noto Sans CJK SC","Arial";font-size:14px;color:#403c37;selection-background-color:#f4ebd9;selection-color:#42392b;}
QMainWindow, QDialog {background:#f9f8f5;}
QWidget#ground, QScrollArea#scroll {background:#f1f2f4;}
QFrame, QLabel, QCheckBox {border:0;background:transparent;}
QToolTip {color:#fff;background:#595249;padding:5px;border:0;}
QFrame#rail {border-right:1px solid #beb39c;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #f4efe4,stop:1 #ebe5d8);}
QLabel#brand {color:#615749;font-size:23px;font-weight:700;}
QLabel#eyebrow {font-weight:600;color:#75664e;font-size:12px;}
QLabel#dbTitle {color:#514a40;font-weight:600;font-size:15px;}
QFrame#railRule {background:#cfc4ad;}
QLabel#title {font-weight:700;font-size:25px;color:#3e3931;}
QLabel#subtitle {color:#746d63;font-size:13px;}
QLabel#panelTitle {font-weight:600;font-size:16px;color:#474037;}
QLabel#label {font-size:13px;color:#5e574b;font-weight:500;}
QLabel#muted {color:#746c60;font-size:13px;}
QLabel#badge {color:#796142;background:#f7f1e4;border-radius:5px;font-size:12px;font-weight:600;padding:3px 8px;}
QLabel#small {font-size:12px;color:#746d63;}
QLabel#status {font-size:13px;color:#70614a;}
QFrame#panel {background:white;border:1px solid #c5c2b8;border-radius:11px;}
QFrame#sectionHeader {background:#f8f5ee;border:0;border-top-left-radius:10px;border-top-right-radius:10px;border-bottom:1px solid #dad2c1;}
QFrame#sectionHeader QLabel#badge {background:white;border:1px solid #e0d6c2;}
QFrame#sectionHeader QFrame#segment {background:#eee9df;border:1px solid #ded6c6;}
QFrame#key {background:#fffaf0;border:1px solid #e9deca;border-radius:9px;}
QFrame#rule {background:#dedbd3;}
QFrame#segment {background:#f4f1e9;border-radius:7px;}
QPushButton {background:white; border:1px solid #dfd9cc; border-radius:7px; color:#635644;font-weight:500; padding:0 13px;min-height:33px;}
QPushButton:hover {background:#fcf9f2;border-color:#ceb994;color:#756045;}
QPushButton:pressed {background:#f6efdf;}
QPushButton:focus {border-color:#b9a27a;}
QPushButton:disabled {color:#a0998c;background:#faf9f6;border-color:#edeae3;}
QPushButton#nav {color:#655e52;background:transparent; border:none; text-align:left; padding:0 12px;min-height:45px;border-radius:8px;font-size:14px;}
QPushButton#nav:hover {background:#fffdf6;color:#6b5b43;}
QPushButton#nav:checked {background:#fffefb;color:#594320;border:1px solid #cbb894;border-left:4px solid #b18a48;border-top-left-radius:4px;border-bottom-left-radius:4px;padding:0 11px 0 8px;font-weight:600;}
QPushButton#nav:disabled {color:#938465;}
QPushButton#primary {background:qlineargradient(x1:0,y1:0,x2:.3,y2:1,stop:0 #f9f2e3,stop:1 #f2e5c7); color:#63502f;border:1px solid #d9c7a2; font-weight:600; min-height:36px;padding:0 20px;}
QPushButton#primary:hover {background:#f3e4c3;}
QPushButton#primary:pressed {background:#eadbb9;}
QPushButton#primary:disabled {background:#f6f3ec;border-color:#e9e2d3;color:#999180;}
QPushButton#headerAction {background:#ffffff;border:1px solid #bfab87;border-radius:6px;color:#6b522c;min-height:28px;padding:0 10px;font-size:13px;font-weight:500;}
QPushButton#headerAction:hover {background:#fcf6e7;border-color:#ab894d;}
QPushButton#headerAction:focus {border-color:#927038;}
QPushButton#headerAction:pressed {background:#f0e1c0;border-color:#987545;}
QPushButton#headerAction:disabled {background:#f6f4ef;border-color:#dcd6ca;color:#9e988e;}
QPushButton#link, QPushButton#tool {background:transparent;border:0;min-height:26px;padding:0 5px;font-size:13px;color:#7e6541;}
QPushButton#tool {color:#756b5d;}
QPushButton#link:hover,QPushButton#tool:hover,QPushButton#tool:checked {color:#735934;background:#f7f1e4;}
QPushButton#link:disabled,QPushButton#tool:disabled {color:#a69f92;}
QPushButton#seg {border:none;color:#726856;font-size:13px;background:transparent;border-radius:5px;min-height:26px;padding:0 11px;}
QPushButton#seg:checked {background:white;color:#7c6441;font-weight:600;}
QPushButton#seg:hover {color:#806440;}
QPushButton#tab {font-size:14px;color:#695f50;font-weight:500;background:#fdfcfa;border:1px solid #ccc4b6;border-radius:0;padding:0 9px;min-height:32px;}
QPushButton#tab[side="left"] {border-top-left-radius:7px;border-bottom-left-radius:7px;border-right:none;}
QPushButton#tab[side="right"] {border-top-right-radius:7px;border-bottom-right-radius:7px;border-left:none;}
QPushButton#tab:checked {background:#f2e5c6;color:#604318;border:1px solid #b9a16e;font-weight:600;}
QPushButton#tab:!checked:hover {background:#f8f1e1;color:#684d22;}
QPushButton#tab:focus {border-color:#95743a;}
QLineEdit,QComboBox,QSpinBox,QDateTimeEdit,QPlainTextEdit {background:#ffffff;color:#39362f;border:1px solid #ded9cf;border-radius:7px;min-height:34px;padding:0 10px;}
QLineEdit:hover,QComboBox:hover,QDateTimeEdit:hover,QSpinBox:hover,QPlainTextEdit:hover {border-color:#caba9c;}
QLineEdit:focus,QComboBox:focus,QDateTimeEdit:focus,QSpinBox:focus,QPlainTextEdit:focus {border-color:#b49b70;}
QLineEdit:disabled,QComboBox:disabled,QDateTimeEdit:disabled,QCheckBox:disabled,QPlainTextEdit:disabled {color:#999183;}
QComboBox,QDateTimeEdit,QSpinBox {padding-right:25px;}
QSpinBox::up-button,QSpinBox::down-button {border:none;width:24px;subcontrol-origin:padding;}
QSpinBox::up-button {subcontrol-position:top right;}
QSpinBox::down-button {subcontrol-position:bottom right;}
QSpinBox::up-arrow {image:url("@@/up.svg");width:13px;height:13px;}
QSpinBox::down-arrow {image:url("@@/down.svg");width:13px;height:13px;}
QComboBox::drop-down,QDateTimeEdit::drop-down {border:none;width:30px;}
QComboBox::down-arrow {image:url("@@/down.svg");width:15px;height:15px;}
QDateTimeEdit::down-arrow {image:url("@@/date.svg");width:17px;height:17px;}
QComboBox QLineEdit {border:0;padding:0;min-height:22px;background:transparent;}
QComboBox QAbstractItemView {background:white;border:1px solid #e8e1d5;outline:0;selection-background-color:#f6efdc;selection-color:#675335;padding:4px;}
QComboBox QAbstractItemView::item {min-height:30px;}
QPlainTextEdit {background:#fffefa;padding:10px;}
QPlainTextEdit#log {background:#fffefa;color:#524d46;font-size:13px;border:none;padding:12px 16px;}
QCheckBox {spacing:8px;min-height:23px;font-size:13px;}
QCheckBox#emphasis {font-size:15px;font-weight:600;color:#675439;}
QCheckBox::indicator,QListWidget::indicator {width:15px;height:15px;background:white;border:1px solid #ccc3b0;border-radius:4px;}
QCheckBox::indicator:hover,QListWidget::indicator:hover {border-color:#a99470;}
QCheckBox::indicator:checked,QListWidget::indicator:checked {border-color:#cab994;background:#f4ead3;image:url("@@/check.svg");}
QCheckBox::indicator:disabled,QListWidget::indicator:disabled {border-color:#dad5cb;background:#efece4;}
QListWidget {border:0;background:transparent;outline:0;font-size:13px;}
QListWidget::item {border:0;padding:6px 6px;border-radius:5px;}
QListWidget::item:hover {background:#faf7f0;}
QListWidget::item:selected {background:#f6efde;color:#6a573a;}
QTableView {background:white;alternate-background-color:#fbf9f4;border:none;gridline-color:#eeeae2;selection-background-color:#f5ecd6;selection-color:#483a26;outline:none;font-size:13px;}
QHeaderView::section,QTableCornerButton::section {color:#625642;background:#f7f4ec;font-size:13px;font-weight:600;border:0;border-right:1px solid #e9e4d9;border-bottom:1px solid #e9e4d9;padding:6px;}
QHeaderView::section:vertical {font-weight:400;color:#746d63;}
QProgressBar {border:none;background:#f4f0e6;color:#4f493c;text-align:center;font-size:12px;min-height:21px;border-radius:5px;}
QProgressBar::chunk {background:#e6d7b4;border-radius:4px;}
QScrollBar:vertical {background:transparent;width:10px;margin:1px;}
QScrollBar:horizontal {background:transparent;height:10px;margin:1px;}
QScrollBar::handle {background:#dcd5c6;border-radius:4px;min-height:25px;min-width:25px;}
QScrollBar::handle:hover {background:#c5b596;}
QScrollBar::add-line,QScrollBar::sub-line {height:0;width:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QCalendarWidget QWidget#qt_calendar_navigationbar {background:#e8dec6;}
QCalendarWidget QToolButton {color:#635135;background:transparent;padding:5px;}
QCalendarWidget QAbstractItemView {background:white;selection-background-color:#ede0c3;selection-color:#52452a;}
""".replace("@@", assets)


def apply_theme(app):
    from PySide6.QtGui import QPalette, QColor, QFontDatabase, QFont
    from PySide6.QtGui import QIcon

    app.setStyle("Fusion")
    palette = app.style().standardPalette()
    for role, value in [
        (QPalette.Window, "#f9f8f5"),
        (QPalette.Base, "#ffffff"),
        (QPalette.Text, "#443d35"),
        (QPalette.Highlight, "#857252"),
        (QPalette.HighlightedText, "#ffffff"),
        (QPalette.PlaceholderText, "#908779"),
    ]:
        palette.setColor(role, QColor(value))
    app.setPalette(palette)
    choices = ["Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC"]
    family = next((x for x in choices if x in QFontDatabase.families()), app.font().family())
    font = QFont(family)
    font.setPixelSize(14)
    app.setFont(font)
    app.setWindowIcon(QIcon(str(Path(assets) / "SqlAngel.png")))
    app.setStyleSheet(APP_QSS)
