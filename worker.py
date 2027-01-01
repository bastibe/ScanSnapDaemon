"""One tray-controlled document per process. stdout is a JSON line stream."""
import json
import os
from pathlib import Path
import select
import sys
import traceback
import tomllib

import scansnap


class StopListening(Exception):
    pass


def report(title, detail="", current=0, total=0, timeout=0):
    if title == "Scanning":
        control.listening = False
    print(json.dumps([title, detail, current, total, timeout]), file=channel, flush=True)


class Control:
    images = False
    previous = None
    listening = True

    def __call__(self, state):
        if state != self.previous:
            report("Idle", state)
            self.previous = state
        if select.select([sys.stdin], [], [], 0)[0]:
            command = sys.stdin.readline().strip()
            if command in ("scan", "images"):
                self.images = command == "images" and bool(state["page-loaded"]) and not state["cover-open"]
                return True
            raise StopListening
        return False


if __name__ == "__main__":
    os.umask(0o077)
    # Keep native SANE and child process output off the JSON pipe.
    channel = os.fdopen(os.dup(sys.stdout.fileno()), "w")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    scansnap.status = report
    control = Control()
    try:
        output = Path(sys.argv[1])
        if output == Path.home() / "Scans":
            output.mkdir(exist_ok=True, parents=True)
        # Read naming instructions from the settings file, not the process list.
        provider = None
        if len(sys.argv) > 4:
            if sys.argv[4].startswith("{"):  # Tray still running from the previous release
                provider = json.loads(sys.argv[4])
            else:
                prefs = Path(sys.argv[4])
                if prefs.is_file():
                    provider = tomllib.loads(prefs.read_text()).get("naming")
        name = scansnap.scan(output, cleanup=sys.argv[2] == "True", control=control,
                            pattern=sys.argv[3] if len(sys.argv) > 3 else scansnap.DEFAULT_PATTERN,
                            provider=provider,
                            local_work=Path.home() / ".local/state/scansnap")
        report("Images saved" if control.images else "PDF saved", name, timeout=4000)
    except StopListening:
        pass
    except Exception as error:
        if isinstance(error, RuntimeError) and control.listening:
            report("Unavailable", str(error))
        else:
            traceback.print_exc()
            report("Scanner stopped", str(error), timeout=6000)
