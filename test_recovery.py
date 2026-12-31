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
        def feed(device, batch, offset, on_side):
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
        def feed(device, batch, offset, on_side):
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

    def test_processing_starts_before_feeder_exits(self):
        from threading import Event
        started = Event()
        write(self.work, 1)
        (self.work / "side-000002.pnm.part").touch()

        def run(side, jpeg, cleanup):
            started.set()
            return side

        with patch("scansnap.subprocess.Popen") as popen, patch("scansnap.process_side", run):
            child = popen.return_value.__enter__.return_value
            child.returncode = None

            def wait(timeout):
                if not child.waited:
                    child.waited = True
                    raise scansnap.subprocess.TimeoutExpired("scanimage", timeout)
                self.assertTrue(started.wait(2))
                child.returncode = 7

            child.waited = False
            child.wait.side_effect = wait
            with scansnap.ThreadPoolExecutor(max_workers=2) as pool:
                queue = scansnap.PageQueue(pool, self.work, True)
                scansnap.capture("test", self.work, on_side=queue.submit)
                self.assertEqual(list(queue.jobs), [self.work / "side-000001.pnm"])

    def test_orphan_failure_is_ignored_and_replacement_is_distinct(self):
        first = self.work / "feed-000000"
        second = self.work / "feed-000001"
        first.mkdir()
        second.mkdir()
        write(first, 1, 2, 3)
        write(second, 4, 5)
        sides = scansnap.complete_pairs(first) + scansnap.complete_pairs(second)
        orphan = first / "side-000003.pnm"

        def run(side, jpeg, cleanup):
            if side == orphan:
                raise ValueError("abandoned front")
            return side

        with patch("scansnap.process_side", run), scansnap.ThreadPoolExecutor(max_workers=2) as pool:
            queue = scansnap.PageQueue(pool, self.work, True)
            self.assertIsInstance(queue.submit(orphan).exception(), ValueError)
            for path in reversed(sides):
                queue.submit(path)
            self.assertEqual(queue.finish(sides), sides)
            self.assertEqual(len(queue.jobs), 5)
