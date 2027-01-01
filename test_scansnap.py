from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

import scansnap
import worker


class ScanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name)
        self.work = self.output / ".scanning-test"
        self.work.mkdir()

    def test_image_command_preserves_pixels_and_blank_back(self):
        front = Image.new("RGB", (4, 3), "white")
        front.putpixel((0, 0), (12, 88, 123))
        back = Image.new("RGB", front.size, "white")
        def capture(device, batch, offset, on_side):
            self.assertIsNone(on_side)
            files = [batch / f"side-{i:06d}.pnm" for i in (1, 2)]
            for image, path in zip((front, back), files):
                image.save(path)
            return files

        state = {"scan": 0, "page-loaded": 1, "cover-open": 0}
        with patch("worker.report"), patch("scansnap.events", return_value=(("scanner", state) for _ in range(1))), \
             patch("worker.select.select", return_value=([1], [], [])), \
             patch("worker.sys.stdin") as stdin, patch("scansnap.capture", capture), \
             patch("scansnap.publish") as publish:
            stdin.readline.return_value = "images\n"
            name = scansnap.scan(self.output, control=worker.Control(), pattern="{subject}")
            publish.assert_not_called()
        paths = sorted(self.output.glob("*.png"))
        self.assertEqual(len(paths), 2)
        self.assertEqual(name, paths[1].name)
        self.assertTrue(name.endswith(" - 002.png"))
        for path, expected in zip(paths, (front, back)):
            with Image.open(path) as image:
                self.assertEqual(image.mode, "RGB")
                self.assertEqual(image.size, expected.size)
                self.assertEqual(image.tobytes(), expected.transpose(Image.Transpose.ROTATE_180).tobytes())
        copy = scansnap.deliver(paths[0], self.output, paths[0].name)
        self.assertTrue(copy.name.endswith(" - 001 (2).png"))

    def test_pdf_and_collision(self):
        existing = self.output / "test.pdf"
        existing.write_bytes(b"previous")
        front = Image.new("RGB", (1600, 1800), "white")
        draw = ImageDraw.Draw(front)
        font = ImageFont.truetype("DejaVuSans.ttf", 36)
        for i in range(24):
            draw.text((100, 100 + 60 * i), f"Document number {i}. Please keep this receipt for your records.",
                      fill="black", font=font)
        sides = [self.work / "front.pnm", self.work / "back.pnm"]
        front.rotate(178, fillcolor="white").save(sides[0])
        Image.new("RGB", front.size, "white").save(sides[1])
        pdf = scansnap.publish(sides, self.work, "test")
        self.assertEqual(pdf.name, "test (2).pdf")
        self.assertEqual(existing.read_bytes(), b"previous")
        text = subprocess.check_output(["pdftotext", pdf, "-"])
        self.assertEqual(text.count(b"\f"), 1)
        self.assertIn(b"receipt", text.lower())

    def test_all_blank_preserves_originals(self):
        sides = [self.work / "front.pnm", self.work / "back.pnm"]
        for side in sides:
            Image.new("RGB", (300, 450), "white").save(side)
        with self.assertRaisesRegex(ValueError, "blank"):
            scansnap.publish(sides, self.work, "test")
        self.assertTrue(all(side.exists() for side in sides))
        self.assertFalse(list(self.output.glob("*.pdf")))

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

    def test_default_orientation_before_ocr(self):
        image = Image.new("RGB", (600, 900), "white")
        ImageDraw.Draw(image).rectangle((90, 90, 150, 150), fill="blue")
        side = self.work / "drawing.pnm"
        image.save(side)
        with patch("scansnap.recognize", side_effect=lambda path: path):
            page, = scansnap.process([side], self.work, cleanup=True)
        with Image.open(page) as rotated:
            self.assertLess(rotated.getpixel((480, 780))[0], 50)
            self.assertGreater(rotated.getpixel((120, 120))[0], 240)

    def test_manual_scan_without_sensor_change(self):
        def changes(heartbeat):
            self.assertTrue(heartbeat)
            for _ in range(2):
                yield "scanner", {"scan": 0, "page-loaded": 1, "cover-open": 0}
        with patch("scansnap.events", changes):
            commands = iter([False, True])
            self.assertEqual(scansnap.wait_for_button(control=lambda state: next(commands)), "scanner")
