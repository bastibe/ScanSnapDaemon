"""Desktop controller for the ScanSnap worker."""
from datetime import datetime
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
    QDialog, QDialogButtonBox, QPlainTextEdit,
    QComboBox, QLineEdit, QFormLayout, QLabel, QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QToolButton,
    QVBoxLayout, QWidget)

from monitor import CONFIG
from overlay import Overlay
from scanner_icon import install_icons, scanner_icon, state_for
import inference
from duplicates import version
from output import (DEFAULT_PATTERN, DOCUMENT_PATTERN, DOCUMENT_FIELDS, TOKENS,
                    filename, needs_metadata)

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


class PromptEditor(QDialog):
    def __init__(self, parent, prompt):
        super().__init__(parent)
        self.setWindowTitle("Document naming prompt")
        self.resize(660, 480)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Instructions for extracting date, sender, subject and summary"))
        self.editor = QPlainTextEdit()
        self.editor.setPlainText(prompt or inference.DEFAULT_PROMPT)
        layout.addWidget(self.editor)
        note = QLabel("ScanSnap appends these requirements automatically and sends the OCR "
                      "text separately.\n\n" + inference.REQUIREMENTS)
        note.setWordWrap(True)
        note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel |
                                   QDialogButtonBox.RestoreDefaults)
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self.restore)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def restore(self):
        self.editor.selectAll()
        self.editor.insertPlainText(inference.DEFAULT_PROMPT)


class DuplicateReview(QDialog):
    """Offer a comparison without delaying the next scan or taking focus."""

    def __init__(self, match):
        super().__init__()
        self.setWindowTitle("ScanSnap · Possible duplicate")
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.match = match
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("The text in these two scans is very similar. Both PDFs are saved."))
        form = QFormLayout()
        for title, key in (("Earlier PDF", "old"), ("New PDF", "new")):
            path = Path(match[key])
            button = QPushButton()
            name = self.fontMetrics().elidedText(path.name, Qt.ElideMiddle, 390)
            button.setText(name.replace("&", "&&"))
            button.setToolTip(str(path))
            button.clicked.connect(lambda checked=False, p=path:
                                   QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))))
            form.addRow(title, button)
        layout.addLayout(form)
        layout.addWidget(QLabel("Click a filename to inspect it. Closing this window keeps both."))
        buttons = QDialogButtonBox()
        trash = buttons.addButton("Move new PDF to Trash…", QDialogButtonBox.ActionRole)
        trash.setAutoDefault(False)
        trash.clicked.connect(self.trash)
        keep = buttons.addButton("Keep both", QDialogButtonBox.AcceptRole)
        keep.setDefault(True)
        keep.clicked.connect(self.accept)
        layout.addWidget(buttons)

    def trash(self):
        new = Path(self.match["new"])
        confirm = QMessageBox(QMessageBox.Question, "ScanSnap", "",
                              QMessageBox.Yes | QMessageBox.Cancel, self)
        confirm.setTextFormat(Qt.PlainText)
        confirm.setText(f"Move the new scan to Trash?\n{new.name}")
        confirm.setDefaultButton(QMessageBox.Cancel)
        if confirm.exec() != QMessageBox.Yes:
            return
        try:
            for key in ("new", "old"):
                path = Path(self.match[key])
                if path.is_symlink() or version(path) != self.match[key + "_version"]:
                    raise ValueError("A file has changed since the comparison.")
            subprocess.run(["gio", "trash", "--", str(new)], check=True,
                           stderr=subprocess.DEVNULL)
        except (ValueError, OSError, subprocess.SubprocessError):
            QMessageBox.warning(self, "ScanSnap", "Could not safely move the scan to Trash. "
                                "Check both files in the scans folder.")
            return
        self.accept()


class Desktop(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ScanSnap Settings")
        self.setWindowIcon(QIcon.fromTheme("scanner"))
        self.overlay = Overlay()
        prefs = tomllib.loads(PREFS.read_text()) if PREFS.exists() else {}
        self.output = Path(prefs.get("output", Path.home() / "Scans"))
        self.pattern = prefs.get("filename", DEFAULT_PATTERN)
        self.provider = prefs.get("naming", {})
        self.check_duplicates = prefs.get("check_duplicates", True)
        self.checker = QProcess(self)
        self.checker.readyReadStandardOutput.connect(self.matches)
        self.pending_reviews = []
        self.review = None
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
        self.open_action = self.menu.addAction("Open ScanSnap", self.settings)
        self.menu.addSeparator()
        self.manual = self.menu.addAction("Scan now", self.scan)
        self.pause_action = self.menu.addAction("Pause automatic scanning", self.pause)
        self.menu.addSeparator()
        self.folder = self.menu.addAction("Open scans folder", self.open_folder)
        self.external = self.menu.addAction("Open NAPS2", self.open_naps)
        self.menu.addSeparator()
        self.exit_action = self.menu.addAction("Quit", self.quit)
        self.tray = QSystemTrayIcon(self)
        # Ubuntu AppIndicators requires a menu path and routes single clicks
        # to the menu. Other desktops can activate the window directly.
        if "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":"):
            self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate)
        self.build_settings()
        self.update_state("Connecting…")
        self.tray.show()
        self.usb_action = b""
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
        form = QFormLayout()
        location = QHBoxLayout()
        self.location = QLineEdit()
        location.addWidget(self.location)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.choose)
        location.addWidget(browse)
        form.addRow("Save in", location)
        self.pattern_box = QComboBox()
        self.pattern_box.setEditable(True)
        self.pattern_box.addItems([DEFAULT_PATTERN, DOCUMENT_PATTERN, "Scan {date} {hour}-{minute}-{second}",
                                   "{year}{month}{day}_{time}", "Scan {date}", "Scan"])
        self.pattern_box.setToolTip("Edit freely using " + ", ".join("{" + k + "}" for k in (*TOKENS, *DOCUMENT_FIELDS)))
        self.pattern_box.currentTextChanged.connect(self.preview_name)
        form.addRow("Filename", self.pattern_box)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.PlainText)
        form.addRow("Example", self.preview)
        self.naming_enabled = QCheckBox("Use AI for document naming")
        form.addRow(self.naming_enabled)
        self.service = QComboBox()
        for label, key in [("Hetzner Inference", "hetzner"),
                           ("Local server", "local")]:
            self.service.addItem(label, key)
        form.addRow("Provider", self.service)
        self.local_url = QLineEdit()
        form.addRow("Local API URL", self.local_url)
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.Password)
        self.secret.setPlaceholderText("Leave blank to use GNOME Keyring")
        form.addRow("Hetzner token", self.secret)
        self.models = QComboBox()
        self.models.setEditable(True)
        self.models.setMinimumContentsLength(16)
        self.models.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.models.lineEdit().setPlaceholderText("Select or enter model ID")
        self.fetch = QPushButton("Load models")
        self.fetch.clicked.connect(self.load_models)
        model_row = QHBoxLayout()
        model_row.addWidget(self.models, 1)
        model_row.addWidget(self.fetch)
        form.addRow("Model", model_row)
        self.edit_prompt = QPushButton("Edit prompt…")
        self.edit_prompt.clicked.connect(self.open_prompt)
        form.addRow("Instructions", self.edit_prompt)
        self.lookup = QProcess(self)
        self.lookup.finished.connect(self.models_loaded)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        form.addRow(self.notice)
        self.form = form
        self.model_row = model_row
        self.service.currentIndexChanged.connect(self.models.clear)
        self.service.currentIndexChanged.connect(self.provider_changed)
        self.naming_enabled.toggled.connect(self.provider_changed)
        layout.addLayout(form)
        self.paper = QCheckBox("Whiten paper and remove edge shadows")
        self.login = QCheckBox("Start automatically at login")
        self.duplicates = QCheckBox("Check for duplicate PDFs in the save folder")
        layout.addWidget(self.duplicates)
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
            configured = self.provider.get("provider") in ("hetzner", "local")
            self.naming_enabled.setChecked(configured and self.provider.get("enabled", True))
            self.prompt = self.provider.get("prompt", "")
            self.location.setText(str(self.output))
            self.pattern_box.setCurrentText(self.pattern)
            self.secret.clear()
            self.service.setCurrentIndex(max(0, self.service.findData(self.provider.get("provider", "off"))))
            self.local_url.setText(self.provider.get("local", inference.LOCAL))
            self.provider_changed()
            self.models.setCurrentText(self.provider.get("model", ""))
            self.preview_name()
            self.duplicates.setChecked(self.check_duplicates)
            self.paper.setChecked(self.cleanup)
            self.login.setChecked(AUTOSTART.exists())
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def open_prompt(self):
        dialog = PromptEditor(self, self.prompt)
        if dialog.exec() == QDialog.Accepted:
            text = dialog.editor.toPlainText().strip()
            self.prompt = "" if text == inference.DEFAULT_PROMPT else text
        dialog.deleteLater()

    def provider_changed(self):
        enabled = self.naming_enabled.isChecked()
        provider = self.service.currentData() if enabled else "off"
        self.form.setRowVisible(self.service, enabled)
        self.form.setRowVisible(self.secret, provider == "hetzner")
        self.form.setRowVisible(self.local_url, provider == "local")
        self.form.setRowVisible(self.edit_prompt, provider != "off")
        self.form.setRowVisible(self.model_row, provider != "off")
        self.preview_name()
        if provider == "off":
            self.notice.setText("No text is sent. Patterns with document fields use the scan timestamp instead.")
        else:
            where = "Hetzner" if provider == "hetzner" else "the local server"
            self.notice.setText(f"Using document fields sends up to 16,000 characters of OCR text "
                                f"to {where}. No images or PDF are sent.")
        QTimer.singleShot(0, self.adjustSize)

    def options(self):
        provider = self.service.currentData()
        local = self.local_url.text().strip() if provider == "local" else inference.LOCAL
        if self.naming_enabled.isChecked():
            inference.endpoint(provider, local)
        return dict(enabled=self.naming_enabled.isChecked(), provider=provider, local=local,
                    model=self.models.currentText().strip())

    def load_models(self):
        try:
            options = self.options()
        except ValueError as error:
            QMessageBox.warning(self, "ScanSnap", str(error))
            return
        if options["enabled"] and options["provider"] == "hetzner":
            options["key"] = self.secret.text().strip()
        self.fetch.setEnabled(False)
        self.lookup.start("/usr/bin/python3", [str(ROOT / "inference.py"), "models"])
        self.lookup.write(json.dumps(options).encode())
        self.lookup.closeWriteChannel()

    def models_loaded(self, code, _status):
        self.fetch.setEnabled(True)
        if not self.isVisible():
            return
        data = bytes(self.lookup.readAllStandardOutput()).decode()
        if code:
            QMessageBox.warning(self, "Could not load models", data.strip())
            return
        selected = self.models.currentText()
        self.models.clear()
        self.models.addItems(json.loads(data))
        self.models.setCurrentText(selected)

    def activate(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick, QSystemTrayIcon.MiddleClick):
            self.settings()

    def preview_name(self):
        try:
            pattern = self.pattern_box.currentText()
            if not self.naming_enabled.isChecked() and needs_metadata(pattern):
                pattern = DEFAULT_PATTERN
            text = filename(pattern, datetime.now(),
                            dict(date="2026-03-19", sender="Muster GmbH", subject="Rechnung"))
        except ValueError as error:
            text = str(error)
        self.preview.setText(self.preview.fontMetrics().elidedText(text, Qt.ElideMiddle, 340))
        self.preview.setToolTip(text)

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Save scans in", self.location.text())
        if path:
            self.location.setText(path)

    def save(self):
        try:
            selected = Path(self.location.text()).expanduser()
            if not selected.is_absolute() or not selected.is_dir() or not os.access(selected, os.W_OK):
                raise ValueError("Choose an existing writable folder.")
            pattern = self.pattern_box.currentText().strip()
            filename(pattern, datetime.now())
            options = self.options()
            if self.prompt:
                options["prompt"] = self.prompt
            if options["enabled"] and needs_metadata(pattern) and not options["model"]:
                raise ValueError("Choose a naming provider and model, or use a date-only pattern.")
            if options["enabled"] and options["provider"] == "hetzner":
                result = subprocess.run(["/usr/bin/python3", str(ROOT / "inference.py"), "save"],
                                        input=json.dumps({"key": self.secret.text().strip()}),
                                        text=True, capture_output=True, timeout=30)
                if result.returncode:
                    raise ValueError("Enter a Hetzner token and unlock GNOME Keyring.")
            PREFS.parent.mkdir(parents=True, exist_ok=True)
            data = f'output = {json.dumps(str(selected), ensure_ascii=False)}\n'
            data += f'filename = {json.dumps(pattern, ensure_ascii=False)}\n'
            data += f'check_duplicates = {str(self.duplicates.isChecked()).lower()}\n'
            data += f'cleanup = {str(self.paper.isChecked()).lower()}\n'
            data += "\n[naming]\n"
            for key, value in options.items():
                data += f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
            tmp = PREFS.with_suffix(".tmp")
            tmp.write_text(data)
            tmp.replace(PREFS)
            if self.login.isChecked():
                desktop_entry(AUTOSTART, True)
            else:
                AUTOSTART.unlink(missing_ok=True)
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            QMessageBox.warning(self, "ScanSnap", str(error))
            return
        self.output = selected
        self.pattern = pattern
        self.provider = options
        self.secret.clear()
        self.cleanup = self.paper.isChecked()
        self.check_duplicates = self.duplicates.isChecked()
        if not self.check_duplicates:
            self.checker.kill()
            self.pending_reviews.clear()
        self.hide()
        if not self.busy and not self.paused and not self.handoff:
            self.release()

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output)))

    def update_state(self, text, ready=False, loaded=False):
        print(text, flush=True)
        self.summary.setText(f"ScanSnap S1300i   ·   {text}")
        self.open_action.setText(f"Open ScanSnap · {text}")
        self.tray.setToolTip(self.summary.text())
        state = state_for(text, ready=ready, busy=self.busy, paused=self.paused or self.handoff)
        if state != getattr(self, "icon_state", None):
            self.icon_state = state
            self.tray.setIcon(scanner_icon(state))
        self.manual.setEnabled(ready and loaded)
        self.pause_action.setText("Resume automatic scanning" if self.paused else "Pause automatic scanning")
        self.pause_action.setEnabled(not self.busy and not self.handoff)
        self.external.setEnabled(not self.busy and not self.handoff and bool(shutil.which("naps2")))

    def usb_event(self):
        while self.usb.canReadLine():
            line = bytes(self.usb.readLine()).strip().lower()
            if line.startswith(b"action="):
                self.usb_action = line.partition(b"=")[2]
            if line.startswith((b"product=4c5/128d/", b"product=04c5/128d/")):
                if self.retry.isActive():
                    self.retry.start(250)
                elif not (self.paused or self.handoff or self.busy or self.quitting):
                    if self.usb_action == b"remove":
                        self.update_state("Scanner unavailable")
                    # Some backends keep returning cached sensors after unplug.
                    # Release the stale USB address and discover the new device.
                    self.release()

    def start(self):
        if self.worker.state() != QProcess.NotRunning or self.paused or self.handoff or self.quitting:
            return
        self.retry.stop()
        self.active_output = self.output
        self.worker.start("/usr/bin/python3", ["-u", str(ROOT / "worker.py"),
                                              str(self.output), str(self.cleanup), self.pattern, str(PREFS)])

    def messages(self):
        while self.worker.canReadLine():
            title, detail, current, total, timeout = json.loads(bytes(self.worker.readLine()))
            if title == "Idle":
                if self.paused or self.handoff or self.quitting or self.restarting:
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
                if self.saved and self.check_duplicates:
                    self.check_pdf(self.active_output / detail)
                self.busy = title in ("Scanning", "Processing", "OCR", "Saving PDF", "Naming", "Paused")
                if self.jammed and self.quitting:
                    self.quit()
                    continue
                self.update_state("Scan paused" if title == "Paused" else title)
                self.overlay.report(title, detail, current, total, timeout)

    def check_pdf(self, path):
        if self.checker.state() == QProcess.NotRunning:
            self.checker.start("/usr/bin/python3", [str(ROOT / "duplicates.py")])
        self.checker.write((json.dumps(str(path)) + "\n").encode())

    def matches(self):
        while self.checker.canReadLine():
            match = json.loads(bytes(self.checker.readLine()))
            if self.check_duplicates:
                self.pending_reviews.append(match)
        self.next_review()

    def next_review(self):
        if self.review is None and self.pending_reviews:
            self.review = DuplicateReview(self.pending_reviews.pop(0))
            self.review.finished.connect(self.review_done)
            self.review.show()

    def review_done(self):
        self.review.deleteLater()
        self.review = None
        self.next_review()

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
    try:
        install_icons()
    except OSError:
        pass  # The tray also supports in-memory pixmaps.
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
    desktop.checker.kill()
    desktop.checker.waitForFinished(1000)
    desktop.usb.kill()
    desktop.usb.waitForFinished(1000)
    server.close()


if __name__ == "__main__":
    main()
