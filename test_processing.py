import unittest

from PIL import Image, ImageDraw

from processing import prepare, trim_tail


class PageTest(unittest.TestCase):
    def setUp(self):
        self.page = Image.new("RGB", (600, 900), "white")
        self.draw = ImageDraw.Draw(self.page)

    def test_blank_with_bed(self):
        self.draw.rectangle((0, 800, 599, 899), fill=(145, 145, 145))
        self.assertEqual(trim_tail(self.page).height, 800)
        self.assertIsNone(prepare(self.page))

    def test_signature(self):
        self.draw.line([(100, 100), (180, 130), (210, 80)], fill="gray", width=4)
        self.assertEqual(prepare(self.page).mode, "L")

    def test_small_colored_mark(self):
        self.draw.rectangle((100, 300, 135, 320), fill="blue")
        self.assertEqual(prepare(self.page).mode, "RGB")

    def test_faint_reverse_print(self):
        self.draw.text((120, 110), "bleed through", fill=(240, 240, 240))
        self.assertIsNone(prepare(self.page))
