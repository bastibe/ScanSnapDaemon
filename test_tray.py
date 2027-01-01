"""Run with QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest test_tray."""
import os
import tempfile
import unittest
from unittest.mock import patch

try:
    import tray
except ModuleNotFoundError as error:
    if error.name != "PySide6":
        raise
    raise unittest.SkipTest("Requires PySide6") from error


class TrayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = tray.QApplication.instance() or tray.QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        prefs = tray.Path(tmp.name) / "settings.toml"
        with patch.object(tray.QProcess, "start"), patch.object(tray, "PREFS", prefs):
            self.desktop = tray.Desktop()
        self.addCleanup(self.desktop.deleteLater)

    def test_pause_resume(self):
        d = self.desktop
        with patch.object(d.worker, "start") as start:
            d.pause()
            self.assertTrue(d.paused)
            d.start()
            start.assert_not_called()
            d.pause()
            start.assert_called_once()

    def test_handoff(self):
        d = self.desktop
        with patch.object(tray.subprocess, "Popen") as launch, patch.object(d.worker, "start") as start:
            d.open_naps()
            launch.assert_called_once()
            self.assertFalse(d.pause_action.isEnabled())
            launch.return_value.poll.return_value = None
            d.check_naps()
            start.assert_not_called()
            launch.return_value.poll.return_value = 0
            d.check_naps()
            start.assert_called_once()

    def test_handoff_while_paused(self):
        d = self.desktop
        d.pause()
        with patch.object(tray.subprocess, "Popen"), patch.object(d.worker, "start") as start:
            d.open_naps()
            d.check_naps()
            self.assertTrue(d.paused)
            start.assert_not_called()

    def test_no_handoff_during_scan(self):
        d = self.desktop
        d.busy = True
        d.update_state("Scanning")
        self.assertFalse(d.pause_action.isEnabled())
        self.assertFalse(d.external.isEnabled())

    def test_disconnect_and_retry(self):
        d = self.desktop
        with patch.object(d.worker, "canReadLine", side_effect=[True, False]), \
             patch.object(d.worker, "readLine", return_value=b'["Unavailable","",0,0,0]'):
            d.finished(0, tray.QProcess.NormalExit)
        self.assertIn("unavailable", d.summary.text())
        self.assertTrue(d.retry.isActive())
        with patch.object(d.usb, "canReadLine", side_effect=[True, False]), \
             patch.object(d.usb, "readLine", return_value=b"PRODUCT=4c5/128d/100"):
            d.usb_event()
        self.assertEqual(d.retry.interval(), 250)
        d.pause()
        self.assertFalse(d.retry.isActive())

    def test_output_preferences(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = tray.Path(tmp)
            with patch.object(tray, "PREFS", root / "settings.toml"), \
                 patch.object(tray, "AUTOSTART", root / "startup.desktop"):
                d = self.desktop
                d.settings()
                d.location.setText(tmp)
                d.pattern_box.setCurrentText("Letter {year}")
                self.assertTrue(d.preview.text().startswith("Letter "))
                d.save()
                prefs = tray.tomllib.loads(tray.PREFS.read_text())
                self.assertEqual(prefs["filename"], "Letter {year}")
                self.assertEqual(prefs["output"], tmp)

    def test_naming_preferences_exclude_token(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = tray.Path(tmp)
            with patch.object(tray, "PREFS", root / "settings.toml"), \
                 patch.object(tray, "AUTOSTART", root / "startup.desktop"), \
                 patch.object(tray.subprocess, "run") as save:
                save.return_value.returncode = 0
                d = self.desktop
                d.settings()
                d.location.setText(tmp)
                d.pattern_box.setCurrentText(tray.DOCUMENT_PATTERN)
                d.naming_enabled.setChecked(True)
                d.service.setCurrentIndex(d.service.findData("hetzner"))
                d.secret.setText("test-token")
                d.models.setCurrentText("example-model")
                d.save()
                raw = tray.PREFS.read_text()
                self.assertNotIn("test-token", raw)
                self.assertNotIn("test-token", str(save.call_args.args))
                self.assertEqual(tray.tomllib.loads(raw)["naming"]["model"], "example-model")
                d.settings()
                self.assertEqual(d.models.currentText(), "example-model")
                self.assertFalse(d.secret.text())
                d.naming_enabled.setChecked(False)
                self.assertNotIn("Muster", d.preview.text())
                save.reset_mock()
                d.save()
                save.assert_not_called()
                self.assertFalse(tray.tomllib.loads(tray.PREFS.read_text())["naming"]["enabled"])
                d.settings()
                self.assertFalse(d.naming_enabled.isChecked())
                d.naming_enabled.setChecked(True)
                self.assertEqual(d.models.currentText(), "example-model")
                self.assertIn("Muster", d.preview.text())

    def test_prompt_edit_cancel_save_and_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tray.Path(tmp)
            with patch.object(tray, "PREFS", root / "settings.toml"), \
                 patch.object(tray, "AUTOSTART", root / "startup.desktop"):
                d = self.desktop
                d.settings()
                d.location.setText(tmp)
                d.naming_enabled.setChecked(True)
                d.service.setCurrentIndex(d.service.findData("local"))
                d.models.setCurrentText("example")
                prompt = 'Use German.\nKeep "GmbH" and umlauts like ü.'
                def edit():
                    dialog = self.app.activeModalWidget()
                    dialog.editor.setPlainText(prompt)
                    dialog.accept()
                tray.QTimer.singleShot(0, edit)
                d.open_prompt()
                d.save()
                self.assertEqual(tray.tomllib.loads(tray.PREFS.read_text())["naming"]["prompt"], prompt)
                d.settings()
                def reset():
                    dialog = self.app.activeModalWidget()
                    dialog.restore()
                    dialog.accept()
                tray.QTimer.singleShot(0, reset)
                d.open_prompt()
                self.assertEqual(d.prompt, "")
                d.hide()
                d.settings()
                self.assertEqual(d.prompt, prompt)
                tray.QTimer.singleShot(0, reset)
                d.open_prompt()
                d.save()
                self.assertNotIn("prompt", tray.tomllib.loads(tray.PREFS.read_text())["naming"])

    def test_tray_activation_opens_settings(self):
        for reason in (tray.QSystemTrayIcon.Trigger, tray.QSystemTrayIcon.DoubleClick,
                       tray.QSystemTrayIcon.MiddleClick):
            self.desktop.tray.activated.emit(reason)
            self.assertTrue(self.desktop.isVisible())
            self.desktop.hide()
        self.desktop.open_action.trigger()
        self.assertTrue(self.desktop.isVisible())
        self.desktop.hide()

    def test_scanner_icons(self):
        d = self.desktop
        keys = set()
        for text, expected in [("Scanner unavailable", "closed"), ("Ready", "ready"),
                               ("Scanning", "processing"), ("OCR", "processing"),
                               ("Scan paused", "warning"), ("Paused", "paused")]:
            d.paused = text == "Paused"
            d.busy = text in ("Scanning", "OCR", "Scan paused")
            d.update_state(text, ready=text == "Ready")
            self.assertEqual(d.icon_state, expected)
            self.assertFalse(d.tray.icon().pixmap(24, 24).isNull())
            keys.add(d.tray.icon().cacheKey())
        self.assertEqual(len(keys), 5)

    def test_duplicate_prompt_is_nonblocking_and_checks_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tray.Path(tmp)
            match = {"old": str(root / "old.pdf"), "new": str(root / "new.pdf")}
            for key in ("old", "new"):
                path = tray.Path(match[key])
                path.touch()
                match[key + "_version"] = tray.version(path)
            d = self.desktop
            d.pending_reviews.extend([match, match])
            d.next_review()
            self.assertFalse(d.review.isModal())
            d.review.close()
            self.assertTrue(tray.Path(match["new"]).exists())
            self.assertIsNotNone(d.review)
            with patch.object(tray.QMessageBox, "exec", return_value=tray.QMessageBox.Yes), \
                 patch.object(tray.QMessageBox, "warning"), patch.object(tray.subprocess, "run") as trash:
                tray.Path(match["old"]).write_text("replaced")
                d.review.trash()
                trash.assert_not_called()
                d.review.close()
            self.assertIsNone(d.review)

    def test_disconnect_updates_icon_before_worker_exits(self):
        d = self.desktop
        d.update_state("Ready", ready=True, loaded=True)
        with patch.object(d.usb, "canReadLine", side_effect=[True, True, False]), \
             patch.object(d.usb, "readLine", side_effect=[b"ACTION=remove", b"PRODUCT=4c5/128d/100"]), \
             patch.object(d, "release") as release:
            d.usb_event()
            release.assert_called_once()
        self.assertEqual(d.icon_state, "closed")
        self.assertFalse(d.manual.isEnabled())
