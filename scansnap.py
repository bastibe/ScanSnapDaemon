"""Milestone 1: one button press, one duplex batch, one PDF."""
import argparse
from contextlib import closing
from datetime import datetime
import json
import os
import sys
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image

from monitor import events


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


def wait_for_button(saved=None):
    # Release the SANE handle before scanimage claims the device.
    with closing(events()) as changes:
        pressed = False
        for device, state in changes:
            if saved:
                status("Ready for next document", saved, timeout=4000)
                saved = None
            if state["scan"] and not pressed:
                if state["page-loaded"] and not state["cover-open"]:
                    return device
                status("Check scanner", "Close the cover and load paper", timeout=5000)
                print("Close the cover, load paper and press again.", flush=True)
            elif not state["scan"]:
                print("Waiting for Scan button.", state, flush=True)
            pressed = state["scan"]


def capture(device, work):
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
                status("Scanning", f"{count} page{'s' if count != 1 else ''} scanned")
            if result.returncode is not None:
                break
    # SANE_STATUS_NO_DOCS is the usual end of a feeder batch.
    if result.returncode not in (0, 7):
        raise RuntimeError(f"Scanner stopped with status {result.returncode}")
    return sorted(work.glob("side-*.pnm"))


def publish(sides, work, stamp):
    if not sides or len(sides) % 2:
        raise ValueError("Expected complete duplex pairs")
    pages = []
    for index, side in enumerate(sides):
        status("Saving PDF", f"Page {index + 1} of {len(sides)}", index, len(sides))
        page = work / f"page-{index}.pdf"
        with Image.open(side) as image:
            image.load()
            image.save(page, resolution=300, quality=92, subsampling=0)
        pages.append(page)
    # Keep memory use independent of the number of uncompressed images.
    status("Saving PDF", "Checking document…", len(sides), len(sides))
    pdf = work / "document.pdf"
    subprocess.run(["pdfunite", *pages, pdf], check=True)
    info = subprocess.check_output(["pdfinfo", pdf], env=dict(os.environ, LC_ALL="C"),
                                   text=True)
    if f"Pages: {len(sides)}" not in [" ".join(line.split()) for line in info.splitlines()]:
        raise RuntimeError("Unexpected PDF page count")
    # Same filesystem, atomic publication without overwriting existing scans.
    number = 1
    while True:
        suffix = "" if number == 1 else f" ({number})"
        destination = work.parent / f"{stamp}{suffix}.pdf"
        try:
            os.link(pdf, destination)
            return destination
        except FileExistsError:
            number += 1


def scan(output, saved=None):
    device = wait_for_button(saved)
    stamp = datetime.now().strftime("%Y-%m-%d %H%M%S")
    work = Path(tempfile.mkdtemp(prefix=".scanning-", dir=output))
    print("Scanning into", work, flush=True)
    try:
        sides = capture(device, work)
        destination = publish(sides, work, stamp)
    except BaseException:
        print("Unfinished scan retained in", work, flush=True)
        raise
    print(f"Saved {len(sides)} sides to {destination}", flush=True)
    shutil.rmtree(work)
    return destination.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Exit after one document")
    parser.add_argument("--output", type=Path, default=Path.home() / "Scans")
    parser.add_argument("--no-overlay", action="store_true", help="Run without desktop feedback")
    args = parser.parse_args()
    os.umask(0o077)
    args.output.mkdir(parents=True, exist_ok=True)
    if not args.no_overlay and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        status.start()
    saved = None
    try:
        while True:
            saved = scan(args.output.resolve(), saved)
            if args.once:
                status("PDF saved", saved, timeout=4000)
                break
    except KeyboardInterrupt:
        pass
    except Exception as error:
        status("Scanner stopped", str(error), timeout=6000)
        raise
    finally:
        status.close()
