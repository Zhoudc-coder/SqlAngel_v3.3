"""工作台的可缩放线条图标及双翼标志。"""

from functools import lru_cache
from pathlib import Path
from .style import assets

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget, QLabel

PATHS = {
    "clock": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3.5 2",
    "layers": "M12 3 2 8l10 5 10-5zM2 12l10 5 10-5M2 16l10 5 10-5",
    "bin": "M3 8V4a1 1 0 0 1 1-1h4m8 0h4a1 1 0 0 1 1 1v4M3 16v4a1 1 0 0 0 1 1h4m8 0h4a1 1 0 0 0 1-1v-4M7 8v8m3-8v8m4-8v8m3-8v8",
    "swap": "M3 7h17l-4-4m5 14H4l4 4M4 17l4-4m12-6-4 4",
    "sliders": "M3 5h4m4 0h10M3 12h10m4 0h4M3 19h3m4 0h11M11 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0m6 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0m-7 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    "table": "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M3 9h18M3 14.5h18M9 9v11",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
    "db": "M3.5 6c0-5 17-5 17 0s-17 5-17 0v12c0 5 17 5 17 0V6M3.5 12c0 5 17 5 17 0",
    "schema": "M8 10V4q0-1 1-1h6q1 0 1 1v5H8M12 9v4M5 16v-3h14v3M2 16h6v5H2zM16 16h6v5h-6z",
    "gear": "M10 2h4l.6 2.5 2 .9L19 4l2.6 3.4-1.7 2 .4 2.3L22 13l-1.3 4-2.5-.2-1.7 1.9.1 2.1-4 1.2-1.4-2.2-2.3-.4L7 21l-3-3 1.3-2.2-.9-2.1L2 13V9l2.6-.5 1-2-1-2L8 3l1.4 1.6zM15.5 12a3.5 3.5 0 1 0-7 0 3.5 3.5 0 1 0 7 0",
    "folder": "M3 7V6a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v2M3 7v11a2 2 0 0 0 2 2h13q2 0 2.5-2l1.5-8H6l-2 9",
    "shield": "M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5zM8.5 12l2.4 2.5 4.9-5",
    "play": "M6 4.5Q6 3 7.5 4l12 7q1.6 1 0 2l-12 7Q6 21 6 19.5z",
    "export": "M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
    "import": "M12 15V3M7 8l5-5 5 5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
    "log": "M4 5h16M9 12h11M9 19h11M3 11l2 1-2 1M3 18l2 1-2 1",
    "expand": "M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
    "shrink": "M9 3v6H3m12-6v6h6m0 6h-6v6M3 15h6v6",
    "copy": "M9 9h12v12H9zM15 6V3H3v12h3",
    "list": "M9 6h12M9 12h12M9 18h12M3 5h1v1H3zM3 11h1v1H3zM3 17h1v1H3z",
    "columns": "M3 4h18v16H3zM9 4v16m6-16v16",
    "info": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.5",
    "key": "M14 13a6 6 0 1 0-3-3l-8 8v3h4v-3h3v-3h2zM17 7v.5",
    "close": "M5 5l14 14M19 5 5 19",
}
LOGO = Path(assets) / "SqlAngel.png"


def render(svg, w, h):
    pix = QPixmap(2 * w, 2 * h)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter, QRectF(0, 0, 2 * w, 2 * h))
    painter.end()
    pix.setDevicePixelRatio(2)
    return pix


@lru_cache(None)
def icon(name, color="#8b7c63", size=18):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    return QIcon(render(svg, size, size))


def picture(path, w, h):
    label = QLabel()
    pix = QPixmap(str(path)).scaled(2 * w, 2 * h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pix.setDevicePixelRatio(2)
    label.setPixmap(pix)
    label.setFixedSize(w, h)
    return label


class Watermark(QWidget):
    """仅在布局预留的空间内绘制，永远不覆盖交互区。"""

    def __init__(self, asset, opacity):
        super().__init__()
        self.image = QSvgRenderer(str(Path(assets) / asset), self)
        self.opacity = opacity
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        size = self.image.defaultSize()
        if size.isEmpty() or self.height() < 32:
            return
        scale = min(self.width() / size.width(), self.height() / size.height(), 1.0)
        w, h = size.width() * scale, size.height() * scale
        p = QPainter(self)
        p.setOpacity(self.opacity)
        self.image.render(p, QRectF((self.width() - w) * 0.5, (self.height() - h) * 0.5, w, h))
        p.end()
