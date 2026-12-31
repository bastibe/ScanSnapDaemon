"""PDF naming and delivery to local or mounted folders."""
import errno
import os
import re
import shutil

DEFAULT_PATTERN = "{date} {time}"
TOKENS = dict(date="%Y-%m-%d", time="%H%M%S", year="%Y", month="%m",
              day="%d", hour="%H", minute="%M", second="%S")


def filename(pattern, when):
    stem = re.sub(r"\{([a-z]+)\}", lambda m: when.strftime(TOKENS[m[1]])
                  if m[1] in TOKENS else m[0], pattern.strip())
    if stem.lower().endswith(".pdf"):
        stem = stem[:-4].rstrip()
    if not stem or stem.startswith(".") or re.search(r'[{}<>:"/\\|?*\x00-\x1f]', stem):
        raise ValueError("Enter a filename without folders or unknown placeholders.")
    if len(stem.encode()) > 230:
        raise ValueError("Choose a shorter filename.")
    return stem + ".pdf"


def candidates(folder, name):
    yield folder / name
    i = 2
    while True:
        yield folder / f"{name[:-4]} ({i}).pdf"
        i += 1


def deliver(pdf, folder, name):
    """Use atomic hard links locally. Mounted SMB folders may lack link support."""
    for dest in candidates(folder, name):
        try:
            os.link(pdf, dest)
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
            with target, pdf.open("rb") as source:
                shutil.copyfileobj(source, target)
                target.flush()
                os.fsync(target.fileno())
            if dest.stat().st_size != pdf.stat().st_size:
                raise OSError("Incomplete PDF transfer")
            return dest
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
