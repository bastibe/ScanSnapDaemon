from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import scansnap


class ScanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name)
        self.work = self.output / ".scanning-test"
        self.work.mkdir()

    def test_pdf_and_collision(self):
        existing = self.output / "test.pdf"
        existing.write_bytes(b"previous")
        sides = []
        for color in ("red", "green", "blue", "white"):
            side = self.work / f"{color}.pnm"
            Image.new("RGB", (300, 450), color).save(side)
            sides.append(side)
        pdf = scansnap.publish(sides, self.work, "test")
        self.assertEqual(pdf.name, "test (2).pdf")
        self.assertEqual(existing.read_bytes(), b"previous")
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))

    def test_incomplete(self):
        for sides in ([], [Path("one.pnm")]):
            with self.assertRaises(ValueError):
                scansnap.publish(sides, self.work, "test")
        self.assertFalse(list(self.output.glob("*.pdf")))

    @patch("scansnap.subprocess.Popen")
    def test_feeder_status(self, run):
        run.return_value.__enter__.return_value = run.return_value
        run.return_value.returncode = 7
        self.assertEqual(scansnap.capture("test", self.work), [])
        run.return_value.returncode = 9
        with self.assertRaises(RuntimeError):
            scansnap.capture("test", self.work)

    def test_button_and_release(self):
        closed = []
        def changes():
            try:
                for scan, loaded, cover in [(1, 0, 0), (0, 1, 0), (1, 1, 1),
                                            (0, 1, 0), (1, 1, 0)]:
                    yield "scanner", dict(scan=scan, **{"page-loaded": loaded,
                                                       "cover-open": cover})
            finally:
                closed.append(True)
        with patch("scansnap.events", changes):
            self.assertEqual(scansnap.wait_for_button(), "scanner")
        self.assertTrue(closed)

    @patch("scansnap.status")
    @patch("scansnap.subprocess.Popen")
    def test_only_completed_files_count(self, run, report):
        process = run.return_value.__enter__.return_value
        process.returncode = 7
        (self.work / "side-000001.pnm").touch()
        (self.work / "side-000002.pnm.part").touch()
        scansnap.capture("test", self.work)
        report.assert_called_with("Scanning", "1 page scanned")
