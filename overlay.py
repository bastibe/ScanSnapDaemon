"""Non-interactive ScanSnap status window. Receives JSON lines on stdin."""
import json
import os
import sys

from PySide6.QtCore import QSocketNotifier, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QProgressBar, QVBoxLayout


class Overlay(QFrame):
    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("ScanSnap")
        self.setFrameShape(QFrame.Box)
        self.setFrameShadow(QFrame.Plain)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 11, 16, 11)
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)
        self.label.setMinimumWidth(self.fontMetrics().horizontalAdvance("Saving PDF, page 100 of 100"))
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        layout.addWidget(self.bar)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.hide)

    def report(self, title, detail, current, total, timeout):
        self.timer.stop()
        if title == "Scanning":
            text = detail if detail.endswith("scanned") else "Scanning…"
        elif title in ("Processing", "OCR", "Saving PDF", "Saving images", "Naming", "Paused"):
            text = detail
        elif title in ("Ready for next document", "PDF saved", "Images saved"):
            text = title
        else:
            text = f"{title} — {detail}"
        self.label.setText(self.label.fontMetrics().elidedText(text, Qt.ElideRight, 420))
        self.bar.setVisible(not timeout and title != "Paused")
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
