from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from duplicates import fingerprint, similarity, find_match

LETTER = ("Muster GmbH. Ihre Rechnung vom 16.03.2026 über 219,70 EUR. "
          "Wir bedanken uns für Ihren Einkauf und freuen uns über Ihren nächsten Besuch. "
          "Rechnungsnummer 32456. Bitte überweisen Sie den Betrag bis zum Monatsende.")


class DetectionTest(unittest.TestCase):
    def score(self, other):
        return similarity(fingerprint(LETTER), fingerprint(other))

    def test_normalization_and_minor_ocr_error(self):
        self.assertEqual(self.score(LETTER.upper().replace(" ", " \n")), 1)
        self.assertGreater(self.score(LETTER.replace("Einkauf", "EinkaufI")), 0.9)

    def test_distinct_documents(self):
        self.assertEqual(self.score(LETTER.replace("32456", "32457")), 0)
        self.assertEqual(self.score(LETTER + "\f" + LETTER), 0)
        self.assertEqual(self.score("Unrelated text " * 20), 0)
        self.assertEqual(similarity(fingerprint(""), fingerprint("")), 0)
        self.assertEqual(similarity(fingerprint("logo"), fingerprint("logo")), 0)

    def test_page_order(self):
        other = LETTER.replace("219", "220")
        self.assertEqual(similarity(fingerprint(LETTER + "\f" + other),
                                    fingerprint(other + "\f" + LETTER)), 0)

    def test_cache_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "old.PDF"
            new = Path(tmp) / "new.pdf"
            old.write_text(LETTER)
            new.write_text(LETTER)
            cache = {}
            with patch("duplicates.read_pdf", side_effect=lambda p: fingerprint(p.read_text())) as read:
                self.assertEqual(find_match(new, cache)["old"], str(old))
                self.assertEqual(find_match(new, cache)["new"], str(new))
                self.assertEqual(read.call_count, 3)
                old.write_text(LETTER.replace("219", "1200"))
                new.touch()
                self.assertIsNone(find_match(new, cache))

    def test_numeric_columns_reordered(self):
        text = LETTER * 5
        a = fingerprint(text + "Reference 12345   Code 67890")
        b = fingerprint(text + "Code 67890   Reference 12345")
        self.assertGreaterEqual(similarity(a, b), 0.90)

    def test_digits_separated_before_normalization(self):
        self.assertEqual(self.score(LETTER.replace("32456", "32 456")), 0)

    def test_minor_digit_segmentation_on_long_bill(self):
        text = " ".join(f"Item {i} amount {i * 13} EUR" for i in range(100, 140))
        a = fingerprint(text)
        self.assertGreaterEqual(similarity(a, fingerprint(text.replace("1300", "13 00"))), 0.95)
        self.assertEqual(similarity(a, fingerprint(text.replace("1300", "1301"))), 0)
