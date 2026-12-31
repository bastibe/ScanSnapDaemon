"""Desktop controller for the ScanSnap worker."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tomllib

from PySide6.QtCore import QProcess, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QHBoxLayout,
    QLabel, QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QToolButton,
    QVBoxLayout, QWidget)

from monitor import CONFIG
from overlay import Overlay

ROOT = Path(__file__).resolve().parent
PREFS = Path.home() / ".config/scansnap/settings.toml"
AUTOSTART = Path.home() / ".config/autostart/scansnap.desktop"
LAUNCHER = Path.home() / ".local/share/applications/scansnap.desktop"


def desktop_entry(path, background=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    command = f'"{ROOT / "scansnap-desktop"}"'
    if background:
        command += " --background"
    path.write_text(f"""[Desktop Entry]
Type=Application
Name=ScanSnap
Comment=Scan documents with the ScanSnap button
Exec={command}
Icon=scanner
Terminal=false
Categories=Graphics;Scanning;
""")


class Desktop(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ScanSnap Settings")
        self.setWindowIcon(QIcon.fromTheme("scanner"))
        self.overlay = Overlay()
        prefs = tomllib.loads(PREFS.read_text()) if PREFS.exists() else {}
        self.output = Path(prefs.get("output", Path.home() / "Scans"))
        self.cleanup = prefs.get("cleanup", True)
        self.paused = self.busy = self.quitting = self.handoff = False
        self.saved = False
        self.worker = QProcess(self)
        self.worker.setProcessChannelMode(QProcess.ForwardedErrorChannel)
        self.worker.readyReadStandardOutput.connect(self.messages)
        self.worker.finished.connect(self.finished)
        self.retry = QTimer(self, singleShot=True)
        self.retry.timeout.connect(self.start)
        self.naps_timer = QTimer(self)
        self.naps_timer.timeout.connect(self.check_naps)
        self.restarting = False
        self.jammed = False
        self.menu = QMenu(self)
        self.heading = self.menu.addAction("ScanSnap S1300i")
        self.heading.setEnabled(False)
        self.menu.addSeparator()
        self.manual = self.menu.addAction("Scan now", self.scan)
        self.pause_action = self.menu.addAction("Pause automatic scanning", self.pause)
        self.menu.addSeparator()
        self.folder = self.menu.addAction("Open scans folder", self.open_folder)
        self.external = self.menu.addAction("Open NAPS2", self.open_naps)
        self.menu.addSeparator()
        self.menu.addAction("Settings…", self.settings)
        self.exit_action = self.menu.addAction("Quit", self.quit)
        self.tray = QSystemTrayIcon(self)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate)
        self.build_settings()
        self.update_state("Connecting…")
        self.tray.show()
        self.usb = QProcess(self)
        self.usb.readyReadStandardOutput.connect(self.usb_event)
        self.usb.start("udevadm", ["monitor", "--udev", "--subsystem-match=usb", "--property"])
        self.start()

    def build_settings(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        row = QHBoxLayout()
        for action in (self.manual, self.pause_action, self.external):
            button = QToolButton()
            button.setDefaultAction(action)
            row.addWidget(button)
        layout.addLayout(row)
        self.location = QPushButton()
        self.location.clicked.connect(self.choose)
        layout.addWidget(self.location)
        self.paper = QCheckBox("Whiten paper and remove edge shadows")
        self.login = QCheckBox("Start automatically at login")
        layout.addWidget(self.paper)
        layout.addWidget(self.login)
        bottom = QHBoxLayout()
        for label, func in (("Open scans folder", self.open_folder), ("Quit", self.quit),
                            ("Cancel", self.hide), ("Save", self.save)):
            button = QPushButton(label)
            button.clicked.connect(func)
            bottom.addWidget(button)
        layout.addLayout(bottom)

    def settings(self):
        if not self.isVisible():
            self.selected = self.output
            self.location.setText(f"Save to {self.output}…")
            self.paper.setChecked(self.cleanup)
            self.login.setChecked(AUTOSTART.exists())
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def activate(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.settings()

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Save scans in", str(self.selected))
        if path:
            self.selected = Path(path)
            self.location.setText(f"Save to {path}…")

    def save(self):
        try:
            PREFS.parent.mkdir(parents=True, exist_ok=True)
            data = f'output = {json.dumps(str(self.selected), ensure_ascii=False)}\n'
            data += f'cleanup = {str(self.paper.isChecked()).lower()}\n'
            tmp = PREFS.with_suffix(".tmp")
            tmp.write_text(data)
            tmp.replace(PREFS)
            if self.login.isChecked():
                desktop_entry(AUTOSTART, True)
            else:
                AUTOSTART.unlink(missing_ok=True)
        except OSError as error:
            QMessageBox.warning(self, "ScanSnap", str(error))
            return
        self.output = self.selected
        self.cleanup = self.paper.isChecked()
        self.hide()
        if not self.busy and not self.paused and not self.handoff:
            self.release()

    def open_folder(self):
        self.output.mkdir(exist_ok=True, parents=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output)))

    def update_state(self, text, ready=False, loaded=False):
        print(text, flush=True)
        self.summary.setText(f"ScanSnap S1300i   ·   {text}")
        self.heading.setText(self.summary.text())
        self.tray.setToolTip(self.summary.text())
        name = "scanner-symbolic"
        if self.paused or self.handoff:
            name = "media-playback-pause-symbolic"
        elif self.busy:
            name = "dialog-warning-symbolic" if text == "Scan paused" else "document-save-symbolic"
        elif not ready:
            name = "network-offline-symbolic"
        self.tray.setIcon(QIcon.fromTheme(name, QIcon.fromTheme("scanner")))
        self.manual.setEnabled(ready and loaded)
        self.pause_action.setText("Resume automatic scanning" if self.paused else "Pause automatic scanning")
        self.pause_action.setEnabled(not self.busy and not self.handoff)
        self.external.setEnabled(not self.busy and not self.handoff and bool(shutil.which("naps2")))

    def usb_event(self):
        while self.usb.canReadLine():
            line = bytes(self.usb.readLine()).strip().lower()
            if line.startswith((b"product=4c5/128d/", b"product=04c5/128d/")):
                if self.retry.isActive():
                    self.retry.start(250)
                elif not (self.paused or self.handoff or self.busy or self.quitting):
                    # Some backends keep returning cached sensors after unplug.
                    # Release the stale USB address and discover the new device.
                    self.release()

    def start(self):
        if self.worker.state() != QProcess.NotRunning or self.paused or self.handoff or self.quitting:
            return
        self.retry.stop()
        self.worker.start("/usr/bin/python3", ["-u", str(ROOT / "worker.py"),
                                              str(self.output), str(self.cleanup)])

    def messages(self):
        while self.worker.canReadLine():
            title, detail, current, total, timeout = json.loads(bytes(self.worker.readLine()))
            if title == "Idle":
                if self.paused or self.handoff or self.quitting:
                    continue
                loaded = bool(detail["page-loaded"])
                opened = detail["cover-open"]
                self.update_state("Cover open" if opened else "Ready · Paper loaded" if loaded else "Ready",
                                  not opened, loaded)
                if self.saved:
                    self.overlay.report("Ready for next document", "", 0, 0, 4000)
                    self.saved = False
            elif title == "Unavailable":
                self.saved = False
                self.update_state("Scanner unavailable")
            else:
                self.jammed = title == "Paused"
                self.saved = title == "PDF saved"
                self.busy = title in ("Scanning", "Processing", "OCR", "Saving PDF", "Paused")
                if self.jammed and self.quitting:
                    self.quit()
                    continue
                self.update_state("Scan paused" if title == "Paused" else title)
                self.overlay.report(title, detail, current, total, timeout)

    def finished(self, code, exit_status):
        self.messages()
        self.busy = self.jammed = False
        if self.quitting:
            QApplication.quit()
        elif self.handoff:
            self.launch_naps()
        elif self.paused:
            self.update_state("Paused")
        else:
            if code or exit_status == QProcess.CrashExit:
                self.update_state("Scanner unavailable")
            self.retry.start(100 if self.restarting or (self.saved and not code) else 5000)
        self.restarting = False

    def scan(self):
        if self.manual.isEnabled():
            self.worker.write(b"scan\n")
            self.manual.setEnabled(False)

    def release(self):
        self.retry.stop()
        if self.worker.state() == QProcess.NotRunning:
            self.finished(0, QProcess.NormalExit)
        else:
            self.restarting = True
            self.worker.write(b"stop\n")

    def pause(self):
        self.paused = not self.paused
        if self.paused:
            self.update_state("Releasing scanner…")
            self.release()
        else:
            self.update_state("Connecting…")
            self.start()

    def open_naps(self):
        self.handoff = True
        self.update_state("Releasing scanner…")
        self.release()

    def launch_naps(self):
        self.update_state("NAPS2 open")
        env = os.environ.copy()
        if (CONFIG / "dll.conf").exists():
            env["SANE_CONFIG_DIR"] = str(CONFIG)
        try:
            # NAPS2 should stay open if ScanSnap quits during the handoff.
            self.naps = subprocess.Popen(["naps2"], env=env, start_new_session=True)
        except OSError as error:
            self.return_from_naps()
            QMessageBox.warning(self, "ScanSnap", str(error))
            return
        self.naps_timer.start(500)

    def check_naps(self):
        if self.naps.poll() is not None:
            self.naps_timer.stop()
            self.return_from_naps()

    def return_from_naps(self):
        self.handoff = False
        self.update_state("Paused" if self.paused else "Connecting…")
        self.start()

    def quit(self):
        self.quitting = True
        if self.jammed and self.worker.processId():
            # A paused session can wait indefinitely. Leave its files for --resume.
            os.kill(self.worker.processId(), signal.SIGINT)
        else:
            self.release()


def main():
    os.umask(0o077)
    if "--install" in sys.argv:
        desktop_entry(LAUNCHER)
        desktop_entry(AUTOSTART, True)
        return
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("ScanSnap")
    name = str(Path(os.getenv("XDG_RUNTIME_DIR", "/tmp")) / f"scansnap-{os.getuid()}")
    peer = QLocalSocket()
    peer.connectToServer(name)
    if peer.waitForConnected(500):
        return
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    QLocalServer.removeServer(name)
    if not server.listen(name):
        raise RuntimeError(server.errorString())
    desktop = Desktop()

    def reopen():
        server.nextPendingConnection().deleteLater()
        desktop.settings()

    server.newConnection.connect(reopen)
    if "--background" not in sys.argv or not QSystemTrayIcon.isSystemTrayAvailable():
        desktop.settings()
    signal.signal(signal.SIGINT, lambda *_: desktop.quit())
    signal.signal(signal.SIGTERM, lambda *_: desktop.quit())
    tick = QTimer()
    tick.timeout.connect(lambda: None)
    tick.start(300)
    app.exec()
    desktop.usb.kill()
    desktop.usb.waitForFinished(1000)
    server.close()


if __name__ == "__main__":
    main()
