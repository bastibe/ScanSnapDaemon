"""Local, advisory duplicate checks. No document text is written to the cache."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata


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
        # Keep numeric changes significant even in long, otherwise identical bills.
        numbers = hash(tuple(re.findall(r"\d+", normalized)))
        grams = {hash(normalized[i:i+5]) for i in range(len(normalized) - 4)}
        result.append((numbers, frozenset(sorted(grams)[:512])))
    return result


def similarity(left, right):
    if not left or not right or len(left) != len(right):
        return 0
    scores = []
    for (numbers, a), (other_numbers, b) in zip(left, right):
        if numbers != other_numbers:
            return 0
        scores.append(2 * len(a & b) / (len(a) + len(b)))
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
