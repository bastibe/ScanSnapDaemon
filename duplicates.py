"""Local, advisory duplicate checks. No document text is written to the cache."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata
from zlib import crc32


def version(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def fingerprint(text):
    pages = text.removesuffix("\f").split("\f")
    result = []
    for page in pages:
        page = unicodedata.normalize("NFKC", page).casefold()
        normalized = "".join(c for c in page if c.isalnum())
        if len(normalized) < 60:
            return None  # Sparse OCR cannot reliably distinguish photos or forms.
        # Extract before stripping separators. OCR can read columns in a
        # different order, so compare counts rather than sequences.
        numbers = Counter(hash(token) for token in re.findall(r"\d+", page))
        # Sample the same fragments across process restarts.
        grams = {crc32(normalized[i:i+5].encode()) for i in range(len(normalized) - 4)}
        result.append((numbers, frozenset(sorted(grams)[:512])))
    return result


def similarity(left, right):
    if not left or not right or len(left) != len(right):
        return 0
    scores = []
    for (numbers, a), (other_numbers, b) in zip(left, right):
        overlap = 2 * len(a & b) / (len(a) + len(b))
        if numbers != other_numbers:
            # A single substituted number can be a different invoice.
            # Allow segmentation noise only on very similar, number-rich pages.
            missing = (numbers - other_numbers).total()
            added = (other_numbers - numbers).total()
            count = max(numbers.total(), other_numbers.total())
            if (missing == added == 1 or overlap < 0.95
                    or max(missing, added) > min(3, count * 0.05)):
                return 0
        scores.append(overlap)
    return min(scores)


def read_pdf(path):
    # An empty password avoids prompting for encrypted files.
    data = subprocess.check_output(["pdftotext", "-upw", "", "-enc", "UTF-8", str(path), "-"],
                                   stderr=subprocess.DEVNULL, timeout=10)
    return fingerprint(data.decode("utf8", errors="replace"))


def find_match(path, cache):
    current = version(path)
    target = read_pdf(path)
    cache[path] = (current, target)
    if not target:
        return None
    best = None
    for other in path.parent.iterdir():
        if other == path or other.suffix.lower() != ".pdf" or other.name.startswith("."):
            continue
        try:
            if other.is_symlink() or not other.is_file():
                continue
            stamp = version(other)
            if stamp[:2] == current[:2] or stamp[3] > current[3]:
                continue
            if other not in cache or cache[other][0] != stamp:
                cache[other] = (stamp, read_pdf(other))
            score = similarity(target, cache[other][1])
            if score >= 0.90 and (not best or score > best["score"]):
                best = dict(new=str(path), old=str(other), score=score,
                            new_version=current, old_version=stamp)
                if score == 1:
                    break
        except (OSError, subprocess.SubprocessError):
            continue
    return best


if __name__ == "__main__":
    # One low-priority process serializes checks while the scanner stays ready.
    os.nice(10)
    cache = {}
    for line in sys.stdin:
        try:
            match = find_match(Path(json.loads(line)), cache)
            if match:
                print(json.dumps(match), flush=True)
        except (OSError, subprocess.SubprocessError):
            print("Could not check scan for duplicates", file=sys.stderr)
