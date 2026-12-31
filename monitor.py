"""Read S1300i sensors on one open SANE handle. Never initiates a scan."""
import ctypes as c
import os
from pathlib import Path
import time

CONFIG = Path.home() / ".local/share/scansnap/sane"
SENSORS = {"scan", "page-loaded", "top-edge", "cover-open", "power-save"}


def events(*, heartbeat=False):
    if (CONFIG / "dll.conf").exists():
        os.environ.setdefault("SANE_CONFIG_DIR", str(CONFIG))
    sane = c.CDLL("libsane.so.1")
    sane.sane_get_option_descriptor.restype = c.POINTER(c.c_char_p)
    sane.sane_strstatus.restype = c.c_char_p

    def check(status):
        if status:
            raise RuntimeError(sane.sane_strstatus(status).decode())

    def read(index):
        value = c.c_int()
        check(sane.sane_control_option(handle, index, 0, c.byref(value), None))
        return value.value

    handle = c.c_void_p()
    check(sane.sane_init(None, None))
    try:
        devices = c.POINTER(c.POINTER(c.c_char_p))()
        check(sane.sane_get_devices(c.byref(devices), 1))
        i = 0
        while devices[i]:
            name, vendor, model = devices[i][:3]
            if name.startswith(b"epjitsu:") and b"S1300i" in model:
                break
            i += 1
        else:
            raise RuntimeError("No epjitsu S1300i found")
        check(sane.sane_open(name, c.byref(handle)))
        sensors = {}
        for i in range(1, read(0)):
            option = sane.sane_get_option_descriptor(handle, i)[0]
            if option and option.decode() in SENSORS:
                sensors[option.decode()] = i
        if not {"scan", "page-loaded", "cover-open"} <= sensors.keys():
            raise RuntimeError("Missing required scanner sensors")
        previous = {}
        while True:
            state = {key: read(index) for key, index in sensors.items()}
            if heartbeat or state != previous:
                yield name.decode(), state
                previous = state
            time.sleep(0.1)
    finally:
        if handle:
            sane.sane_close(handle)
        sane.sane_exit()


if __name__ == "__main__":
    try:
        for device, state in events():
            print(time.strftime("%T"), device, state, flush=True)
    except KeyboardInterrupt:
        pass
