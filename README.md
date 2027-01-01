# ScanSnap Daemon

Turn a **Fujitsu ScanSnap S1300i** into a one-button PDF scanner on Linux.
Open the feeder, load a document and press the blue button. One batch
produces one searchable PDF in `~/Scans` or a folder you choose.
This is a personal project written by an LLM.

[Installation](#installation) · [User manual](#user-manual) · [Jam recovery](#jam-recovery) · [Troubleshooting](#troubleshooting)

This unofficial desktop app uses SANE over USB. Scanning, cleanup, German
and English OCR, and duplicate checks run locally. [AI naming](#naming-from-the-document)
is optional and off by default.

## Installation

These instructions target Ubuntu 26.10 with GNOME. Run the steps in the
same terminal as your regular desktop user. If SANE already scans with
this device, skip steps 2–4.

### 1. Install dependencies and get the app

Use Python 3.11 or newer. Install the packages for the system Python,
which runs the scanner worker.

```bash
sudo apt update
sudo apt install git curl unshield usbutils sane-utils libsane1 udev libglib2.0-bin \
    python3 python3-pil python3-numpy python3-opencv python3-pyside6.qtwidgets \
    python3-pyside6.qtnetwork qt6-qpa-plugins poppler-utils ocrmypdf \
    tesseract-ocr-deu tesseract-ocr-eng tesseract-ocr-osd fonts-dejavu-core
git clone https://github.com/bastibe/ScanSnapDaemon.git
cd ScanSnapDaemon
```

If you already have the source, enter that directory instead of cloning.
Keep the checkout where you want the app to live.

### 2. Identify the scanner

Connect power and USB, open the feeder and leave it empty. The first
command should show `04c5:128d`. The others check Ubuntu's SANE backend
and the firmware path for the system-wide option below.

```bash
lsusb -d 04c5:128d
grep -x epjitsu /etc/sane.d/dll.conf
grep -B1 '0x128d' /etc/sane.d/epjitsu.conf
```

### 3. Get the S1300i firmware from PFU

The driver is SANE's **epjitsu** backend. It needs `1300i_0D12.nal` on
disk whenever the scanner powers up. The S1300 without the **i** uses
different firmware. The [SANE manual](https://manpages.debian.org/buster/libsane-common/sane-epjitsu.5.en.html)
identifies the firmware as Fujitsu copyright. This repository does not
include it. If you already have the file, go to step 4 from the directory
containing it.

Review the terms on [PFU's ScanSnap Home download page](https://www.pfu.ricoh.com/imaging/ssacc/en/sshoffline.html)
for end-of-support scanners. The following downloads the Windows 4.1.0
offline installer directly from PFU. Allow at least 6 GB free in your
home directory. The [helper](extract_firmware.py) checks the installer
hash and uses `unshield` to unpack it without running Windows code.

```bash
repo="$PWD"
work=$(mktemp -d "$HOME/scansnap-firmware.XXXXXXXX")
cd "$work"
curl -fLO https://origin.pfultd.com/downloads/ss/sshinst/w-410/WinSSHOfflineInstaller_4_1_0.exe
TMPDIR="$work" python3 "$repo/extract_firmware.py" WinSSHOfflineInstaller_4_1_0.exe
echo 'cbea48c6cee675c2ea970944b49b805d665ee659f753a50b83c176973f507591  1300i_0D12.nal' | sha256sum -c -
```

Expect `1300i_0D12.nal: OK`. This checksum identifies the tested copy.
If verification fails, stop and check the installer version.

### 4. Configure SANE and verify detection

**Per-user setup (recommended)** keeps the system configuration untouched.
These commands create or replace the app's two SANE configuration files.


```bash
config="$HOME/.local/share/scansnap/sane"
install -Dm644 1300i_0D12.nal "$config/1300i_0D12.nal"
printf 'epjitsu\n' > "$config/dll.conf"
printf 'firmware %s/1300i_0D12.nal\nusb 0x04c5 0x128d\n' "$config" > "$config/epjitsu.conf"
export SANE_CONFIG_DIR="$config"
scanimage -L
scanimage -A
```

Expect an `epjitsu:` device and options including `ADF Duplex` and
`scan`. The app finds this directory automatically unless you set
`SANE_CONFIG_DIR` yourself. For other SANE clients, export the variable
in their shell first. This configuration enables only epjitsu.

<details>
<summary>Alternative — install for all users</summary>

If step 2 shows the firmware path below and epjitsu is enabled, use
these commands **instead of** the per-user setup.

```bash
sudo install -Dm644 1300i_0D12.nal /usr/share/sane/epjitsu/1300i_0D12.nal
unset SANE_CONFIG_DIR
scanimage -L
```

</details>

### 5. Start ScanSnap

Return to the checkout (`cd "$repo"` if you used the extraction helper).
Once detection works, you can discard the temporary download directory
shown by `echo "$work"`.

```bash
./scansnap-desktop --install
./scansnap-desktop
```

The first command adds the application launcher and enables startup at
login. The second opens Settings. For tray-only startup use
`./scansnap-desktop --background`. A logged-in desktop session is required.
After moving the checkout, repeat `--install` to refresh both entries.

## User manual

### Scan a document

1. Open the feeder and wait for **Ready**. Load the sheets for one PDF.
2. Press the blue button once or click **Scan now** with paper loaded.
3. Watch the corner overlay. It counts sides as the scanner feeds sheets.
   OCR starts during scanning. When the feeder empties, the batch ends
   and the progress bar tracks the remaining work, including blank sides.
4. Wait for **Ready** before starting the next document. Use **Open scans
   folder** to find the PDF.

![Scanning overlay](docs/images/scanning.png)
![Processing overlay](docs/images/processing.png)

### Scan as PNG

Load paper and click **Scan as PNG** in Settings for a one-off image scan.
Each side, including blank backs, becomes a lossless 300 dpi color PNG in
the saved destination. Files use the scan time and side number, for example
`2026-02-03 040506 - 001.png`. The app rotates each side 180° and leaves
all other pixels untouched. It skips cleanup, OCR, AI naming and duplicate
checks. Jam recovery works as usual. **Scan now** and the blue button
still create PDFs.

### Settings and tray controls

![ScanSnap settings with default filename and local processing](docs/images/settings.png)

On Ubuntu GNOME, double-click or middle-click the tray icon to open
ScanSnap directly. A single click opens the AppIndicator menu with
**Open ScanSnap** first. On other desktops use normal tray activation.
Launching **ScanSnap** again also opens the existing settings window. Closing it leaves the listener running. Settings are saved in
`~/.config/scansnap/settings.toml` and apply to the next document.
**Pause automatic scanning** releases the USB device. Use it
before opening another scanner application. Close that application and
click **Resume automatic scanning** to return control to ScanSnap.
**Quit** waits for active processing to finish. Quitting while jammed
leaves the session on disk for recovery.

![Tray icons for closed, ready, processing, paused and warning states](docs/images/icons.png)

The app can start with the scanner closed. It monitors USB events and
retries SANE every five seconds when unavailable. Uncheck **Start
automatically at login** and click **Save** for manual startup.

### Filename and destination

In Settings, choose an existing writable folder or paste an absolute
filesystem path. Select a filename preset or type your own. The preview
uses the current time. The PDF uses the time scanning began, even after
a jam. The default is `{date} {time}`, for example `2026-02-03 040506.pdf`.
Other fields are `{year}`, `{month}`, `{day}`, `{hour}`, `{minute}` and
`{second}`. The extension is optional. Reused names get (2), (3) and so on.

The desktop worker stages scans in `~/.local/state/scansnap/`. Only the
finished PDF or PNG files go to the destination. A mounted folder needs to be available
to the logged-in user. The app does not mount shares or retry failed copies.
After a delivery error, look for document.pdf in the retained .scanning-*
directory. Files on other volumes may be visible while copying.

### Paper cleanup and OCR

Clear **Whiten paper and remove edge shadows** for photos, pale ink or
marks near the edge. Click **Save** to apply changes to future scans.

The scanner captures both sides at 300 dpi in color with A4 width and
automatic length. As each side finishes, the listener trims detected
trailing scanner backing, skips likely blank sides and converts pages
without substantial color to grayscale. It uses local OCRmyPDF and
Tesseract for orientation, deskewing and German and English search text.
Both sides are turned 180 degrees for normal loading before orientation
detection. Pages with little text keep that default. High-confidence
orientation results can override it.
Up to three sides process concurrently while the feeder runs. The PDF
uses only complete duplex pairs in feeder order. If a sheet jams after
its front has reached OCR, that result is ignored when the sheet is
rescanned. Restarting a session reprocesses its completed sheets.

Paper whitening runs before OCR. It estimates the background locally,
reduces bleed-through and masks the outer 1 mm of full-size scans.
Use `--keep-background` on the command line for photographs, pale inks
or content at the edge. This disables whitening and edge masking only.

Blank and color detection are heuristics tuned on the S1300i. The analysis
ignores about 6 mm at each side and 3 mm at the top and bottom to avoid
roller shadows. Faint or marginal marks may be missed. Check important
documents before discarding paper. Sparse text may not trigger rotation.
If every side looks blank or processing fails, the listener exits
and leaves raw pages in the printed hidden .scanning-* directory for manual
recovery. Check free space first (roughly 60 MB per duplex A4 sheet plus
temporary PDF files). These directories can contain sensitive documents.

### Jam recovery

If a sheet misfeeds, open the chute. Wait for the overlay to report the
number of **complete sheets** saved. Clear the path and close the cover.
Reload the remaining sheets, starting with the interrupted sheet, then
press the blue button. The listener waits indefinitely. A normal empty
feeder after resuming finishes the same document. No power cycle is needed
for the tested cover interruption. Repeat these steps as often as needed within one job.

Each attempt writes to its own feed directory. The listener counts only
consecutive pairs of decodable sides, before blank filtering. A partial
front or back is excluded. It cannot detect two sheets passing together
as a single completed sheet. Check the saved count before reloading.

### Duplicate detection

The desktop app checks new PDFs against earlier PDFs directly in the same
folder, even when their filenames differ. Disable **Check for duplicate PDFs
in the save folder** in Settings to opt out. The check runs locally after
saving, independently of AI naming, in a low-priority process. It caches
file versions and text fingerprints in memory until disabled or restarted.
The first check in a large folder can take longer.

A possible duplicate opens a non-blocking comparison window. Click either
filename to inspect it. Closing the window keeps both files. Moving the new
scan to Trash requires confirmation and an unchanged pair of files. There
is no permanent deletion fallback if the destination does not support Trash.

![Possible duplicate with both files saved](docs/images/duplicate.png)

Matching requires the same page count, at least 60 recognized letters or
digits on every page, and high overlap of five-character text fragments
on every corresponding page. Numbers are compared independently of column
order. A single substituted number rules out a match. Very similar pages
with many numbers allow a few OCR splits or merges. This can miss
handwriting, image-only pages and OCR errors in numbers. Matching text alone
cannot establish that signatures, annotations or images are identical.

### Naming from the document

For Hetzner, install the keyring integration first.

```bash
sudo apt install python3-gi gir1.2-secret-1 gnome-keyring
```

Naming is off by default. Check **Use AI for document naming** and choose the filename
preset `{document_date} {sender} - {subject}` or edit it. The preview
uses fictional examples. Select **Hetzner Inference**, paste the Inference
token, click **Load models**, select a chat model and save. The token is stored in
GNOME Keyring as ScanSnap · Hetzner Inference. Clear the stored entry in
Passwords and Keys to remove the credential. Uncheck **Use AI for document naming** and save to stop requests for
new scans. Your model, prompt, token and filename pattern are retained.
Patterns containing document fields temporarily use the scan timestamp.
Other patterns continue to work unchanged.

Use **Edit prompt…** under Document naming to change the extraction
instructions for either provider. Confirm with **OK**, then **Save**.
**Restore Defaults** or an empty editor returns to the built-in prompt.
The read-only JSON requirements are appended automatically. OCR text
is sent as a separate user message. The custom prompt is stored as plain
text in the settings file and goes to the selected model with every naming
request, so keep credentials out of it.

For **Local server**, enter a loopback URL such as
`http://127.0.0.1:8080/v1`. The server must implement an OpenAI-compatible
chat completions endpoint. Model IDs may be typed manually. The local
option does not send an API key. Model discovery sends no document data.

Only patterns using document fields trigger inference. After OCR the app
sends layout-preserving text, including potentially sensitive data, to the
selected endpoint. It sends at most 16,000 characters, favoring the beginning
and end of longer documents. Images and PDF files stay on the computer
until normal PDF delivery. No other provider is tried on failure.

- `{document_date}` uses the issue date in YYYY-MM-DD format, falling back
  to the scan date. `{date}` still means the scan date.
- `{sender}` and `{company}` both use the issuing organization or person.
- `{subject}` uses the original subject line or main heading without labels
  such as “Betreff:”. Only documents without one get a short generated
  description in the document language. Filename length and character
  limits still apply.

The model is asked about the primary document in each batch. Review the
results, particularly for mixed documents or multiple dates. Partial
results can use “Unknown sender” and “Document”. If the model fails or
returns no metadata the app uses the scan timestamp. The standalone
listener and manual session recovery do not contact a model.
Extracted values are sanitized and shortened for portable filenames.

## Troubleshooting

**Scanner unavailable** — Check power and USB with step 2, then verify
firmware discovery with step 4. Quit the tray app before running any
scanner commands. Only one client can use the scanner at a time.

**Button does nothing** — From the checkout, open the scanner and run
`python3 monitor.py`. Press the button once without paper. Look for
`scan` changing from 0 to 1. Stop with Ctrl+C before restarting ScanSnap.

**No tray icon** — Check that GNOME's AppIndicator extension is enabled.
You can always launch ScanSnap again to reopen Settings.

**Interrupted session** — Look for retained sessions with
`ls -ld ~/.local/state/scansnap/.scanning-*`. For a delivery failure,
check for a completed `document.pdf` before attempting a rescan.

If the listener exits mid-feed, use the directory printed in the terminal
to resume explicitly. Replace the example path with the actual one.

```bash
python3 scansnap.py --once --resume ~/.local/state/scansnap/.scanning-XXXXXXXX
```

This reuses the original timestamp, output directory and background setting.
Only resume a session after its original process has stopped. The listener
leaves old sessions alone on normal startup to avoid combining documents.
Keep unrelated files out of session directories. After a successful save
the application removes the entire session, including incomplete sides.

## Standalone command-line listener

```bash
python3 scansnap.py
```

Open the S1300i before launching. The program finds the user configuration
automatically unless SANE_CONFIG_DIR is already set. Close other
scanner clients including monitor.py. Load paper and press the blue button.
Each batch produces a timestamped PDF in ~/Scans. Ctrl+C stops the listener.
Use `--once` for one document or `--output DIRECTORY` to change the destination.
Use `--filename 'Scan {date} {time}'` to set the name. The standalone
listener stages raw images inside its output directory.

### Desktop feedback

On a desktop the listener launches a separate PySide6 process. Its small
click-through window appears at the bottom right of the primary screen
via X11 or XWayland. Native Wayland placement depends on the compositor.
When the feeder is running, the window counts completed sides, not physical
sheets. After feeding, processing progress includes sides already finished
and blank sides that needed no OCR.
In continuous mode the ready message appears after SANE reopens the
device. In one-shot mode the window confirms the save and exits.
Use `--no-overlay` to run without Qt. Scanning continues if the UI exits.

The system Qt package above suffices. For local development the launcher
prefers .venv/bin/python for the overlay if present. Install PySide6-Essentials
in that environment if you use it.

Run `python3 -m unittest` for tests without hardware.

See [hardware notes and raw duplex tests](docs/hardware.md) for SANE
options, firmware hashes and manual interruption tests.

## Remove the desktop integration

Quit ScanSnap, then remove `~/.local/share/applications/scansnap.desktop`
and `~/.config/autostart/scansnap.desktop`. This leaves your PDFs,
settings, firmware and recovery sessions in place.
