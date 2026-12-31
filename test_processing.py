import unittest

from PIL import Image, ImageDraw

from processing import prepare, trim_tail, whiten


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

    def test_tinted_paper_and_ink(self):
        image = Image.new("RGB", (600, 900), (211, 199, 183))
        pen = ImageDraw.Draw(image)
        pen.line((100, 100, 500, 100), fill=(20, 40, 160), width=5)
        pen.line((100, 200, 500, 200), fill=(40, 40, 40), width=4)
        result = whiten(image)
        self.assertEqual(result.getpixel((300, 400)), (255, 255, 255))
        red, green, blue = result.getpixel((300, 100))
        self.assertGreater(blue - red, 100)
        self.assertLess(max(result.getpixel((300, 200))), 80)

    def test_gray_shadow(self):
        image = Image.linear_gradient("L").point(lambda x: 180 + x // 5)
        result = whiten(image)
        self.assertEqual(result.mode, "L")
        self.assertEqual(result.getextrema(), (255, 255))

    def test_broad_highlighter_strokes(self):
        image = Image.new("RGB", (600, 900), (215, 220, 230))
        draw = ImageDraw.Draw(image)
        draw.rectangle((50, 200, 550, 300), fill=(220, 215, 150))
        draw.rectangle((50, 400, 550, 500), fill=(135, 205, 230))
        result = whiten(image)
        self.assertEqual(result.getpixel((300, 250)), (220, 215, 150))
        self.assertEqual(result.getpixel((300, 450)), (135, 205, 230))
        self.assertEqual(result.getpixel((300, 600)), (255, 255, 255))
