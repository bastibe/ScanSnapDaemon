"""File naming and delivery to local or mounted folders."""
import errno
import os
import re
import shutil
import unicodedata
from datetime import date

DEFAULT_PATTERN = "{date} {time}"
TOKENS = dict(date="%Y-%m-%d", time="%H%M%S", year="%Y", month="%m",
              day="%d", hour="%H", minute="%M", second="%S")


DOCUMENT_PATTERN = "{document_date} {sender} - {subject}"
DOCUMENT_FIELDS = ("document_date", "sender", "company", "subject")
INVALID = re.compile(r'[{}<>:"/\\|?*\x00-\x1f]')
RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)", re.I)


def needs_metadata(pattern):
    return any("{" + key + "}" in pattern for key in DOCUMENT_FIELDS)


def component(text, limit):
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFC", text)
    text = "".join(" " if unicodedata.category(c).startswith("C") else c for c in text)
    text = " ".join(INVALID.sub("-", text).split()).strip(" .-")
    return text.encode()[:limit].decode(errors="ignore").rstrip(" .-")


def filename(pattern, when, fields=None):
    fields = fields or {}
    try:
        issued = date.fromisoformat(fields.get("date", "")).isoformat()
    except (ValueError, TypeError):
        issued = when.date().isoformat()
    sender = component(fields.get("sender"), 72) or "Unknown sender"
    values = {k: when.strftime(v) for k, v in TOKENS.items()}
    values.update(document_date=issued, sender=sender, company=sender,
                  subject=component(fields.get("subject"), 120) or "Document")
    stem = re.sub(r"\{([a-z_]+)\}", lambda m: values.get(m[1], m[0]), pattern.strip())
    if stem.lower().endswith(".pdf"):
        stem = stem[:-4].rstrip()
    if not stem or stem.startswith(".") or INVALID.search(stem):
        raise ValueError("Enter a filename without folders or unknown placeholders.")
    if RESERVED.match(stem):
        stem = "_" + stem
    if len(stem.encode()) > 230:
        if not needs_metadata(pattern):
            raise ValueError("Choose a shorter filename.")
        stem = stem.encode()[:230].decode(errors="ignore").rstrip(" .")
    return stem + ".pdf"


def candidates(folder, name):
    stem, suffix = os.path.splitext(name)
    yield folder / name
    i = 2
    while True:
        yield folder / f"{stem} ({i}){suffix}"
        i += 1


def deliver(source_path, folder, name):
    """Use atomic hard links locally. Mounted SMB folders may lack link support."""
    for dest in candidates(folder, name):
        try:
            os.link(source_path, dest)
            return dest
        except FileExistsError:
            continue
        except OSError as error:
            if error.errno not in (errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.EACCES):
                raise
            break
    # Exclusive creation also protects files written by another computer.
    for dest in candidates(folder, name):
        try:
            target = dest.open("xb")
        except FileExistsError:
            continue
        try:
            with target, source_path.open("rb") as source:
                shutil.copyfileobj(source, target)
                target.flush()
                os.fsync(target.fileno())
            if dest.stat().st_size != source_path.stat().st_size:
                raise OSError("Incomplete file transfer")
            return dest
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
