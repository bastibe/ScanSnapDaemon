from datetime import datetime
import errno
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from output import DEFAULT_PATTERN, deliver, filename


class OutputTest(unittest.TestCase):
    now = datetime(2026, 2, 3, 4, 5, 6)

    def test_patterns(self):
        self.assertEqual(filename(DEFAULT_PATTERN, self.now), "2026-02-03 040506.pdf")
        self.assertEqual(filename("Brief {year}{month}{day} {hour}-{minute}-{second}.PDF",
                                  self.now), "Brief 20260203 04-05-06.pdf")
        for bad in ("", ".pdf", "/tmp/file", "../x", "{unknown}", "bad:name"):
            with self.assertRaises(ValueError):
                filename(bad, self.now)

    def test_other_filesystem(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "input.pdf"
            pdf.write_bytes(b"new")
            (root / "scan.pdf").write_bytes(b"previous")
            with patch("output.os.link", side_effect=OSError(errno.EXDEV, "other volume")):
                dest = deliver(pdf, root, "scan.pdf")
                self.assertEqual(dest.name, "scan (2).pdf")
                self.assertEqual(dest.read_bytes(), b"new")
                self.assertEqual((root / "scan.pdf").read_bytes(), b"previous")
                with patch("output.os.fsync", side_effect=OSError("transfer failed")):
                    with self.assertRaises(OSError):
                        deliver(pdf, root, "failed.pdf")
                self.assertFalse((root / "failed.pdf").exists())
                self.assertTrue(pdf.exists())
