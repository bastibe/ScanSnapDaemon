from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import scansnap


def write(batch, *values):
    for i, value in enumerate(values, 1):
        Image.new("RGB", (30, 30), (value, 0, 0)).save(batch / f"side-{i:06d}.pnm")


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    @patch("scansnap.resume_button", return_value="reopened")
    def test_multiple_interruptions(self, button):
        def feed(device, batch, offset):
            if batch.name.endswith("0"):
                write(batch, 1, 2, 3)
                raise scansnap.InterruptedFeed()
            self.assertEqual(device, "reopened")
            if batch.name.endswith("1"):
                write(batch, 4, 5)
                (batch / "side-000003.pnm.part").touch()
                raise scansnap.InterruptedFeed()
            self.assertEqual(offset, 4)
            write(batch, 6, 7)
            return sorted(batch.glob("*.pnm"))

        with patch("scansnap.capture", feed):
            paths = scansnap.acquire(self.work, "initial")
        self.assertEqual([args[0][0] for args in button.call_args_list], [1, 2])
        self.assertEqual([p.read_bytes()[-3] for p in paths], [1, 2, 4, 5, 6, 7])

    @patch("scansnap.resume_button", return_value="reopened")
    def test_restart_after_truncated_back(self, button):
        batch = self.work / "feed-000000"
        batch.mkdir()
        write(batch, 1, 2, 3, 4)
        (batch / "side-000004.pnm").write_bytes(b"P6\n30 30\n255\n")
        def feed(device, batch, offset):
            write(batch, 5, 6)
            return sorted(batch.glob("*.pnm"))
        with patch("scansnap.capture", feed):
            paths = scansnap.acquire(self.work)
        button.assert_called_once_with(1)
        self.assertEqual([p.read_bytes()[-3] for p in paths], [1, 2, 5, 6])

    def test_wait_for_closed_cover_and_new_press(self):
        def changes():
            for scan, cover, edge in [(1, 1, 0), (1, 0, 1), (0, 0, 0), (1, 0, 0)]:
                yield f"{cover}-{edge}", {"scan": scan, "cover-open": cover,
                                           "top-edge": edge, "page-loaded": 1}
        with patch("scansnap.events", changes):
            self.assertEqual(scansnap.wait_for_button(sheets=1), "0-0")
