"""Non-interactive ScanSnap status window. Receives JSON lines on stdin."""
import json
import os
import sys

from PySide6.QtCore import QSocketNotifier, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QProgressBar, QVBoxLayout, QWidget


class Overlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("ScanSnap status")
        self.setFixedWidth(326)
        self.setStyleSheet("""
            QWidget#panel {background:#19232e; border:1px solid #42505d; border-radius:14px;}
            QLabel {color:#ced9e4; font-size:14px;}
            QLabel#brand {color:#69decb; font-size:11px; font-weight:700; letter-spacing:2px;}
            QLabel#title {color:white; font-size:19px; font-weight:600;}
            QProgressBar {background:#364955; border:0; border-radius:2px;}
            QProgressBar::chunk {background:#69decb; border-radius:2px;}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QWidget()
        panel.setObjectName("panel")
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(6)
        self.title = QLabel()
        self.detail = QLabel()
        for label, name in [(QLabel("SCANSNAP"), "brand"), (self.title, "title"),
                            (self.detail, "detail")]:
            label.setObjectName(name)
            label.setTextFormat(Qt.PlainText)
            layout.addWidget(label)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(4)
        self.bar.setTextVisible(False)
        layout.addSpacing(6)
        layout.addWidget(self.bar)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.hide)

    def report(self, title, detail, current, total, timeout):
        self.timer.stop()
        self.title.setText(title)
        self.detail.setText(self.detail.fontMetrics().elidedText(detail, Qt.ElideRight, 282))
        self.bar.setVisible(not timeout)
        self.bar.setRange(0, total)
        self.bar.setValue(current)
        self.adjustSize()
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 23, area.bottom() - self.height() - 23)
        self.show()
        if timeout:
            self.timer.start(timeout)


def main():
    # GNOME Wayland does not allow ordinary clients to position top-level windows.
    if os.getenv("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    window = Overlay()
    reader = QSocketNotifier(sys.stdin.fileno(), QSocketNotifier.Read)
    pending = bytearray()

    def receive():
        chunk = os.read(reader.socket(), 8192)
        if not chunk:
            reader.setEnabled(False)
            if window.timer.isActive():
                window.timer.timeout.connect(app.quit)
            else:
                app.quit()
            return
        pending.extend(chunk)
        while b"\n" in pending:
            line, _, rest = pending.partition(b"\n")
            pending[:] = rest
            window.report(*json.loads(line))

    reader.activated.connect(receive)
    app.exec()


if __name__ == "__main__":
    main()
