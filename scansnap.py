"""One button press, one searchable duplex PDF."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from datetime import datetime
import json
import os
import sys
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from PIL import Image

from monitor import events
import inference
from output import DEFAULT_PATTERN, deliver, filename, needs_metadata
from processing import prepare, whiten


class Status:
    """Optional UI in a separate process. A display failure cannot interrupt a scan."""
    process = None

    def start(self):
        env = os.environ.copy()
        venv = Path(__file__).resolve().parent / ".venv"
        python = venv / "bin/python"
        local = venv / "usr/lib/x86_64-linux-gnu"
        if local.exists():
            env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(local), env.get("LD_LIBRARY_PATH")]))
        self.process = subprocess.Popen(
            [python if python.exists() else sys.executable, Path(__file__).with_name("overlay.py")],
            stdin=subprocess.PIPE, text=True, env=env, start_new_session=True)

    def __call__(self, title, detail, current=0, total=0, timeout=0):
        if self.process:
            try:
                print(json.dumps([title, detail, current, total, timeout]),
                      file=self.process.stdin, flush=True)
            except BrokenPipeError:
                self.process.wait()
                self.process = None

    def close(self):
        if self.process:
            try:
                self.process.stdin.close()
            except BrokenPipeError:
                pass
            self.process.wait()


status = Status()


def pause_message(sheets, instruction):
    detail = f"{sheets} sheet{'s' if sheets != 1 else ''} saved. {instruction}"
    status("Paused", detail)
    print("Paused:", detail, flush=True)


def wait_for_button(saved=None, sheets=None, control=None):
    # Release the SANE handle before scanimage claims the device.
    stream = events(heartbeat=True) if control else events()
    with closing(stream) as changes:
        pressed = False
        previous = None
        for device, state in changes:
            manual = control(state) if control else False
            if not manual and state == previous:
                continue
            previous = state
            if saved:
                status("Ready for next document", saved, timeout=4000)
                saved = None
            if sheets is not None:
                if state["cover-open"]:
                    pause_message(sheets, "Clear jam and close cover")
                elif state["top-edge"]:
                    pause_message(sheets, "Clear paper path")
                elif not state["page-loaded"]:
                    pause_message(sheets, "Reload remaining sheets")
                else:
                    pause_message(sheets, "Press Scan to resume")
                if state["cover-open"] or state["top-edge"]:
                    pressed = state["scan"]
                    continue
            if manual or (state["scan"] and not pressed):
                if state["page-loaded"] and not state["cover-open"]:
                    return device
                if sheets is not None:
                    pressed = True
                    continue
                status("Check scanner", "Close the cover and load paper", timeout=5000)
                print("Close the cover, load paper and press again.", flush=True)
            elif not state["scan"]:
                print("Waiting for Scan button.", state, flush=True)
            pressed = state["scan"]


class InterruptedFeed(RuntimeError):
    pass


def capture(device, work, offset=0, on_side=None):
    count = 0
    status("Scanning", "Waiting for first page…")
    with subprocess.Popen([
        "scanimage", "-d", device, "--source", "ADF Duplex", "--mode", "Color",
        "--resolution", "300", "--page-width", "210", "--page-height", "0",
        "--format=pnm", "--batch=side-%06d.pnm",
    ], cwd=work) as result:
        while True:
            try:
                result.wait(timeout=0.15)
            except subprocess.TimeoutExpired:
                pass
            # scanimage renames each .part file only after the side is complete.
            while (work / f"side-{count + 1:06d}.pnm").exists():
                count += 1
                if on_side:
                    on_side(work / f"side-{count:06d}.pnm")
                total = count + offset
                status("Scanning", f"{total} page{'s' if total != 1 else ''} scanned")
            if result.returncode is not None:
                break
    # SANE_STATUS_NO_DOCS is the usual end of a feeder batch.
    if result.returncode in (6, 8, 9):
        raise InterruptedFeed(f"Feeder interrupted (status {result.returncode})")
    if result.returncode not in (0, 7):
        raise RuntimeError(f"Scanner stopped with status {result.returncode}")
    return sorted(work.glob("side-*.pnm"))


def complete_pairs(batch):
    """Only trust a contiguous prefix of fully decoded duplex sheets."""
    sides = []
    for index, path in enumerate(sorted(batch.glob("side-*.pnm")), 1):
        if path.name != f"side-{index:06d}.pnm":
            break
        try:
            with Image.open(path) as image:
                image.load()
        except (OSError, ValueError):
            break
        sides.append(path)
    return sides[:len(sides) // 2 * 2]


def resume_button(sheets):
    pause_message(sheets, "Waiting for scanner")
    while True:
        try:
            return wait_for_button(sheets=sheets)
        except RuntimeError as error:
            # SANE can briefly lose the device after an aborted transfer.
            print(error, flush=True)
            time.sleep(2)


def acquire(work, device=None, on_side=None):
    # A separate directory per feed prevents scanimage from overwriting a
    # completed side or pairing an orphaned front with the next sheet.
    batches = sorted(work.glob("feed-*"))
    sides = [side for batch in batches for side in complete_pairs(batch)]
    if on_side:
        for side in sides:
            on_side(side)
    while True:
        if device is None:
            device = resume_button(len(sides) // 2)
        batch = work / f"feed-{len(batches):06d}"
        batch.mkdir()
        batches.append(batch)
        try:
            files = capture(device, batch, len(sides), on_side)
        except InterruptedFeed as error:
            print(error, flush=True)
            files = None
        complete = complete_pairs(batch)
        sides.extend(complete)
        if complete and complete == files and not any(batch.glob("*.part")):
            return sides
        device = None


def recognize(image):
    page = image.with_suffix(".pdf")
    subprocess.run([
        "ocrmypdf", "--quiet", "--jobs", "1", "--language", "deu+eng",
        "--rotate-pages", "--rotate-pages-threshold", "6", "--deskew",
        "--output-type", "pdf", "--optimize", "1", image, page,
    ], check=True, env=dict(os.environ, OMP_THREAD_LIMIT="1"))
    return page


def process_side(side, jpeg, cleanup):
    with Image.open(side) as source:
        source.load()
        image = prepare(source)
        if image is None:
            return None
        if cleanup:
            image = whiten(image)
        # Default to head-first feeding before automatic orientation.
        image = image.transpose(Image.Transpose.ROTATE_180)
        image.save(jpeg, dpi=(300, 300), quality=85)
    del image
    return recognize(jpeg)


class PageQueue:
    """Schedule each closed file once. Only validated sheets enter the PDF."""

    def __init__(self, pool, work, cleanup):
        self.pool = pool
        self.work = work
        self.cleanup = cleanup
        self.jobs = {}

    def submit(self, side):
        # Paths include the feed directory, so re-feeding after a jam cannot
        # reuse an interrupted sheet's result or overwrite its in-flight JPEG.
        if side not in self.jobs:
            jpeg = self.work / f"page-{len(self.jobs)}.jpg"
            self.jobs[side] = self.pool.submit(process_side, side, jpeg, self.cleanup)
        return self.jobs[side]

    def finish(self, sides):
        jobs = [self.submit(side) for side in sides]
        accepted = set(jobs)
        for job in self.jobs.values():
            if job not in accepted:
                job.cancel()
        remaining = [job for job in jobs if not job.done()]
        total = len(jobs)
        done = total - len(remaining)
        if remaining:
            status("OCR", f"Processing sides, {done} of {total}", done, total)
        for job in as_completed(remaining):
            job.result()
            done += 1
            status("OCR", f"Processing sides, {done} of {total}", done, total)
        pages = []
        for index, job in enumerate(jobs, 1):
            page = job.result()
            if page is None:
                print(f"Skipping blank side {index}", flush=True)
            else:
                pages.append(page)
        if not pages:
            raise ValueError("All sides appear blank. Originals retained.")
        return pages


def process(sides, work, cleanup):
    with ThreadPoolExecutor(max_workers=3) as pool:
        return PageQueue(pool, work, cleanup).finish(sides)


def document_name(pdf, pattern, when, config):
    if not needs_metadata(pattern):
        return filename(pattern, when)
    if config and not config.get("enabled", True):
        return filename(DEFAULT_PATTERN, when)
    if config and config.get("provider") in ("hetzner", "local") and config.get("model"):
        status("Naming", "Reading document details…")
        try:
            fields = inference.from_pdf(pdf, config)
            if fields:
                return filename(pattern, when, fields)
        except Exception as error:
            print("Document naming failed:", type(error).__name__, flush=True)
    status("Naming", "Using scan timestamp", timeout=3500)
    return filename(DEFAULT_PATTERN, when)


def publish(sides, work, stem, cleanup=True, queue=None, folder=None, naming=None):
    if not sides or len(sides) % 2:
        raise ValueError("Expected complete duplex pairs")
    pages = queue.finish(sides) if queue else process(sides, work, cleanup)
    status("Saving PDF", "Checking document…", len(pages), len(pages))
    pdf = work / "document.pdf"
    subprocess.run(["pdfunite", *pages, pdf], check=True)
    info = subprocess.check_output(["pdfinfo", pdf], env=dict(os.environ, LC_ALL="C"),
                                   text=True)
    if f"Pages: {len(pages)}" not in [" ".join(line.split()) for line in info.splitlines()]:
        raise RuntimeError("Unexpected PDF page count")
    name = document_name(pdf, *naming) if naming else stem + ".pdf"
    return deliver(pdf, folder or work.parent, name)


def save_images(sides, work, output, stamp):
    for index, side in enumerate(sides, 1):
        status("Saving images", f"Saving image {index} of {len(sides)}", index - 1, len(sides))
        path = work / f"{stamp} - {index:03d}.png"
        with Image.open(side) as image:
            image.transpose(Image.Transpose.ROTATE_180).save(path, dpi=(300, 300), compress_level=1)
        destination = deliver(path, output, path.name)
    return destination


def scan(output, saved=None, cleanup=True, resume=None, control=None,
         pattern=DEFAULT_PATTERN, local_work=None, provider=None):
    if resume:
        work = resume.resolve()
        marker = work / "session.json"
        if not work.name.startswith(".scanning-") or not marker.is_file():
            raise ValueError("Expected a ScanSnap session directory")
        metadata = json.loads(marker.read_text())
        stamp = datetime.strptime(metadata["stamp"], "%Y-%m-%d %H%M%S").strftime("%Y-%m-%d %H%M%S")
        images = metadata.get("images", False)
        cleanup = metadata["cleanup"]
        pattern = metadata.get("pattern", DEFAULT_PATTERN)
        output = Path(metadata.get("output", work.parent))
        device = None
    else:
        device = wait_for_button(saved, control=control)
        stamp = datetime.now().strftime("%Y-%m-%d %H%M%S")
        root = local_work or output
        root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".scanning-", dir=root))
        images = getattr(control, "images", False)
        metadata = dict(images=images, stamp=stamp, cleanup=cleanup, output=str(output), pattern=pattern)
        (work / "session.json").write_text(json.dumps(metadata))
    print("Scanning into", work, flush=True)
    try:
        if images:
            sides = acquire(work, device)
            destination = save_images(sides, work, output, stamp)
        else:
            with ThreadPoolExecutor(max_workers=3) as pool:
                queue = PageQueue(pool, work, cleanup)
                sides = acquire(work, device, queue.submit)
                naming = (pattern, datetime.strptime(stamp, "%Y-%m-%d %H%M%S"), provider)
                destination = publish(sides, work, stamp, queue=queue, folder=output, naming=naming)
    except BaseException:
        print("Unfinished scan retained in", work, flush=True)
        raise
    print(f"Scanned {len(sides)} sides. Saved {destination.name}.", flush=True)
    shutil.rmtree(work)
    return destination.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--filename", default=DEFAULT_PATTERN, help="Name pattern, e.g. Scan {date} {time}")
    parser.add_argument("--once", action="store_true", help="Exit after one document")
    parser.add_argument("--output", type=Path, default=Path.home() / "Scans")
    parser.add_argument("--no-overlay", action="store_true", help="Run without desktop feedback")
    parser.add_argument("--keep-background", action="store_true",
                        help="Disable paper whitening and edge masking")
    parser.add_argument("--resume", type=Path, help="Resume an interrupted .scanning-* directory")
    args = parser.parse_args()
    filename(args.filename, datetime.now())
    os.umask(0o077)
    args.output.mkdir(parents=True, exist_ok=True)
    if not args.no_overlay and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        status.start()
    saved = None
    try:
        while True:
            saved = scan(args.output.resolve(), saved, cleanup=not args.keep_background, resume=args.resume,
                         pattern=args.filename)
            args.resume = None
            if args.once:
                status("Images saved" if saved.endswith(".png") else "PDF saved", saved, timeout=4000)
                break
    except KeyboardInterrupt:
        pass
    except Exception as error:
        status("Scanner stopped", str(error), timeout=6000)
        raise
    finally:
        status.close()
