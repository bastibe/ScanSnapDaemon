"""Page analysis for the S1300i's 300 dpi RGB scans."""
import cv2 as cv
import numpy as np
from PIL import Image


def trim_tail(image):
    """Remove only a detected trailing scanner bed, never force a paper length."""
    if image.height < 500:
        return image
    tail = image.crop((0, image.height - 300, image.width, image.height))
    rows = np.median(np.asarray(tail.convert("L")), axis=1)
    # The scanner backing is mid-gray on both sides. Look for a sustained
    # brightness drop from the paper to that backing near the end of the scan.
    if not 125 <= rows[-10:].mean() <= 185:
        return image
    smooth = np.convolve(rows, np.ones(10) / 10, mode="valid")
    drops = smooth[:-10] - smooth[10:]
    edge = int(drops.argmax()) + 10
    if drops.max() < 15 or np.percentile(rows[min(edge + 10, 299):], 90) > 190:
        return image
    return image.crop((0, 0, image.width, image.height - 300 + edge))


def largest(mask):
    sizes = cv.connectedComponentsWithStats(mask.astype(np.uint8))[2]
    return int(sizes[1:, cv.CC_STAT_AREA].max(initial=0))


def prepare(image):
    """Return a full-resolution RGB or L page, or None for a likely blank."""
    image = trim_tail(image)
    # Analyze at 100 dpi and ignore a narrow strip of roller/edge shadows.
    small = np.asarray(image.resize((max(1, image.width // 3),
                                     max(1, image.height // 3)), Image.Resampling.BOX))
    if min(small.shape[:2]) > 60:
        small = small[12:-12, 24:-24]
    # Require a connected patch of color to reject isolated sensor noise.
    if largest(np.ptp(small, axis=2) > 40) >= 32:
        return image
    gray = cv.cvtColor(small, cv.COLOR_RGB2GRAY)
    # Local contrast against a morphological closing resists paper tint,
    # shadows and reverse-side print. Keep even a single small ink mark.
    background = cv.morphologyEx(gray, cv.MORPH_CLOSE, np.ones((11, 11), np.uint8))
    contrast = cv.subtract(background, gray)
    if (largest(contrast > 30) < 10 and np.count_nonzero(contrast > 50) < 100
            and np.count_nonzero(gray < 125) < 100):
        return None
    return image.convert("L")


def whiten(image):
    """Estimate the local paper color and map it to white before OCR."""
    pixels = np.asarray(image)
    # Estimate illumination at 75 dpi. Closing fills in text strokes so
    # ink doesn't darken the paper estimate. Use separate RGB channels
    # to compensate for the scanner's color cast on nominally white paper.
    small = cv.resize(pixels, (max(1, image.width // 4), max(1, image.height // 4)),
                      interpolation=cv.INTER_AREA)
    paper = cv.morphologyEx(small, cv.MORPH_CLOSE, np.ones((13, 13), np.uint8))
    # Follow narrow fold shadows more closely than the text-scale estimate.
    nearby = cv.morphologyEx(small, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    paper = cv.addWeighted(paper, 0.6, nearby, 0.4, 0)
    paper = cv.GaussianBlur(paper, (7, 7), 0)
    # Avoid treating large dark graphics as paper.
    paper = np.maximum(paper, 170)
    paper = cv.resize(paper, image.size, interpolation=cv.INTER_LINEAR)
    normalized = cv.divide(pixels, paper, scale=255)
    # A soft white point suppresses bleed-through without binarizing ink.
    curve = np.clip((np.arange(256) - 12) * 255 / (216 - 12), 0, 255)
    clean = cv.LUT(normalized, curve.astype(np.uint8))
    if image.mode == "RGB":
        # Broad highlighter strokes can look like local paper. Protect regions
        # of sustained color, using the original pixels under the mask.
        chroma = cv.GaussianBlur(np.ptp(small, axis=2), (5, 5), 0)
        weight = np.clip((chroma.astype(np.float32) - 30) / 20, 0, 1)
        weight = cv.resize(weight, image.size)
        for channel in range(3):
            clean[:, :, channel] = (pixels[:, :, channel] * weight
                                    + clean[:, :, channel] * (1 - weight))
    # Mask the outer millimeter of roller shadow without changing page size.
    if min(image.size) >= 1000:
        clean[:12] = clean[-12:] = 255
        clean[:, :12] = clean[:, -12:] = 255
    return Image.fromarray(clean)
