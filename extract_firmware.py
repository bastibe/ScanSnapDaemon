"""Extract S1300i firmware from PFU's Windows ScanSnap Home 4.1.0 offline installer."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def read_field(stream):
    data = bytearray()
    while (part := stream.read(2)) != b'\0\0':
        if len(part) != 2 or len(data) > 512:
            raise ValueError('Invalid InstallShield header')
        data.extend(part)
    return data.decode('utf-16le')


def extract(installer, target, directory):
    # InstallShield stores file name, relative path, version and byte count
    # as null-terminated UTF-16LE strings directly before each cabinet.
    with installer.open('rb') as stream:
        marker = 'data1.cab\0Disk1\\data1.cab\0'.encode('utf-16le')
        stream.seek(stream.read(16_000_000).index(marker))
        for name in ('data1.cab', 'data1.hdr', 'data2.cab'):
            if read_field(stream) != name or read_field(stream) != 'Disk1\\' + name:
                raise ValueError(f'Expected {name} in {installer}')
            read_field(stream)  # version
            remaining = int(read_field(stream))
            with (directory / name).open('wb') as output:
                while remaining:
                    chunk = stream.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise EOFError('Truncated installer')
                    output.write(chunk)
                    remaining -= len(chunk)
    subprocess.run(['unshield', 'x', 'data1.cab', target], cwd=directory, check=True)
    result, *others = directory.rglob(target)
    if any(other.read_bytes() != result.read_bytes() for other in others):
        raise ValueError(f"Conflicting copies of {target}")
    return result


def main():
    installer = Path(sys.argv[1]).resolve()
    with installer.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != "176b61dd3c122c6766b2bcf78788bd03a5c1945de5d11eb392fb1b5d805057a9":
        raise ValueError("Expected the tested PFU Windows offline installer 4.1.0")
    for target in ('WinSSHDownloadInstaller.exe', 'WinSSHomeInstaller_4_1_0.exe',
                   '1300i_0D12.nal'):
        with tempfile.TemporaryDirectory() as work:
            result = extract(installer, target, Path(work))
            with result.open('rb') as source, Path(target).open('xb') as dest:
                shutil.copyfileobj(source, dest)
        installer = Path(target).resolve()


if __name__ == '__main__':
    main()
