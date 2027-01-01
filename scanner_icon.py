"""Small scanner silhouettes rendered directly at panel icon resolutions."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QStandardPaths

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF


def state_for(text, *, ready, busy, paused):
    if paused:
        return "paused"
    if text in ("Scan paused", "Cover open", "Scanner stopped"):
        return "warning"
    if busy:
        return "processing"
    return "ready" if ready else "closed"


def render(state, size):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    white = QColor("#f2f4f7")
    dark = QColor("#20262e")
    blue = QColor("#32b5ff")
    with QPainter(pixmap) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size / 24, size / 24)

        def box(x, y, w, h, radius, color):
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

        if state == "closed":
            box(2, 8, 20, 6, 2, white)
        elif state == "ready":
            p.setPen(Qt.NoPen)
            p.setBrush(white)
            p.drawPolygon(QPolygonF([QPointF(3, 3), QPointF(21, 3),
                                     QPointF(19, 12), QPointF(5, 12)]))
            box(6, 5, 12, 5, 0.6, dark)
        elif state == "processing":
            # A static activity ring keeps the panel quiet during long OCR jobs.
            p.setPen(QPen(blue, 2.4, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(8, 1.8, 8, 8), 90 * 16, 280 * 16)
            p.setPen(Qt.NoPen)
            p.setBrush(blue)
            p.drawPolygon(QPolygonF([QPointF(13, 6), QPointF(18.5, 6), QPointF(16, 1)]))
        elif state == "paused":
            for x in (8, 13):
                box(x, 2, 3, 8, 0.5, white)
        elif state == "warning":
            amber = QColor("#ffba52")
            box(10.5, 1, 3, 6, 1, amber)
            box(10.5, 8, 3, 2.5, 1, amber)

        box(0.5, 11, 23, 11, 2.5, dark)
        box(1.5, 12, 21, 9, 1.8, white)
        box(4, 16, 11, 2, 1, dark)
        if state in ("ready", "processing"):
            box(16, 13.5, 6, 6, 3, dark)
            box(17, 14.5, 4, 4, 2, blue)
    return pixmap


def install_icons():
    """Give AppIndicator a distinct theme name to cache for each state."""
    root = Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))
    for size in (16, 24, 32, 48, 64):
        folder = root / "icons/hicolor" / f"{size}x{size}" / "apps"
        folder.mkdir(parents=True, exist_ok=True)
        for state in ("closed", "ready", "processing", "paused", "warning"):
            path = folder / f"scansnap-{state}.png"
            if not path.exists():
                render(state, size).save(str(path))


@lru_cache(maxsize=5)
def scanner_icon(state):
    named = QIcon.fromTheme(f"scansnap-{state}")
    if not named.isNull():
        return named
    icon = QIcon()
    for size in (16, 22, 24, 32, 48, 64):
        icon.addPixmap(render(state, size))
    return icon
