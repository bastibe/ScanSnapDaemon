# ScanSnap S1300i on Ubuntu

## Installation and desktop app

Complete the firmware setup below once. Install the runtime packages on Ubuntu.

```bash
sudo apt install sane-utils libsane1 python3 python3-pil poppler-utils python3-pyside6.qtwidgets \
    python3-opencv python3-numpy ocrmypdf tesseract-ocr-deu tesseract-ocr-eng \
    tesseract-ocr-osd fonts-dejavu-core
./scansnap-desktop --install
./scansnap-desktop --background
```

The installer adds ScanSnap to the current user's application launcher
and login startup. Both entries point at this checkout. Repeat installation
after moving it. To remove the entries, quit and remove
`~/.local/share/applications/scansnap.desktop` and
`~/.config/autostart/scansnap.desktop`.

On Ubuntu GNOME, double-click or middle-click the tray icon to open
ScanSnap directly. A single click opens the AppIndicator menu with
**Open ScanSnap** first. On other desktops use normal tray activation.
Launching **ScanSnap** again also opens the existing settings window. Closing it leaves the listener running. Settings are saved in
`~/.config/scansnap/settings.toml` and apply to the next document.
**Pause automatic scanning** releases the USB device. **Open NAPS2**
releases it before launching NAPS2 with the scanner firmware configuration.
The previous monitoring state returns when that process exits. Close
existing NAPS2 instances first. **Scan now** uses the normal PDF workflow.
**Quit** waits for active processing to finish. Quitting while jammed
leaves the session on disk for recovery.

The desktop app can start with the scanner closed. It monitors USB events
with udevadm and retries SANE every five seconds when unavailable.
Only run one scanner client at a time. Quit the tray app before running
the command-line listener, monitor or recovery commands below.

## Filename and destination

In Settings, choose an existing writable folder or paste an absolute
filesystem path. Select a filename preset or type your own. The preview
uses the current time. The PDF uses the time scanning began, even after
a jam. The default is `{date} {time}`, for example `2026-02-03 040506.pdf`.
Other fields are `{year}`, `{month}`, `{day}`, `{hour}`, `{minute}` and
`{second}`. The extension is optional. Reused names get (2), (3) and so on.

The desktop worker stages scans in `~/.local/state/scansnap/`. Only the
finished PDF goes to the destination. A mounted folder needs to be available
to the logged-in user. The app does not mount shares or retry failed copies.
After a delivery error, look for document.pdf in the retained .scanning-*
directory. Files on other volumes may be visible while copying.

## Duplicate detection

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

Matching requires the same page count, at least 60 recognized letters or
digits on every page, and high overlap of five-character text fragments
on every corresponding page. Numbers are compared independently of column
order. A single substituted number rules out a match. Very similar pages
with many numbers allow a few OCR splits or merges. This can miss
handwriting, image-only pages and OCR errors in numbers. Matching text alone
cannot establish that signatures, annotations or images are identical.

## Naming from the document

Naming is off by default. Check **Use AI for document naming** and choose the filename
preset `{document_date} {sender} - {subject}` or edit it. The preview
uses fictional examples. Select **Hetzner Inference**, paste the Inference
token, click **Load models**, select a chat model and save. This requires
`python3-gi` and `gir1.2-secret-1` on Ubuntu. The token is stored in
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

## Standalone command-line listener

```bash
python3 scansnap.py
```

Open the S1300i before launching. The program finds the user configuration
below automatically unless SANE_CONFIG_DIR is already set. Close other
scanner clients including monitor.py. Load paper and press the blue button.
Each batch produces a timestamped PDF in ~/Scans. Ctrl+C stops the listener.
Use `--once` for one document or `--output DIRECTORY` to change the destination.
Use `--filename 'Scan {date} {time}'` to set the name. The standalone
listener stages raw images inside its output directory.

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
Use `python3 scansnap.py --keep-background` for photographs, pale inks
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
for the tested cover interruption.

Each attempt writes to its own feed directory. The listener counts only
consecutive pairs of decodable sides, before blank filtering. A partial
front or back is excluded. It cannot detect two sheets passing together
as a single completed sheet. Check the saved count before reloading.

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

## Check the connection

Open the feeder and plug in the USB data cable. No paper is needed for discovery.
On Ubuntu 26.10, install the tools and check the vendor and product ID.

```bash
sudo apt install sane-utils libsane1 usbutils unshield python3 curl
lsusb -d 04c5:128d
grep -x epjitsu /etc/sane.d/dll.conf
grep -B1 '0x128d' /etc/sane.d/epjitsu.conf
```

The expected backend is epjitsu. The S1300i uses 1300i_0D12.nal.
The S1300 without the i uses a different firmware file. USB enumeration
alone works without firmware. SANE needs the file available even after a reboot.

## Extract the firmware

PFU lists [ScanSnap Home 4.1.0 under end-of-support scanners](https://www.pfu.ricoh.com/imaging/ssacc/en/sshoffline.html).
Use Python 3.11 or newer. Start in this repository. Use a fresh directory with at least 6 GB free.
The extraction helper reads nested InstallShield cabinets with unshield.
It never launches the Windows executables. Keep the vendor binaries outside Git.

```bash
helper="$PWD/extract_firmware.py"
work=$(mktemp -d)
cd "$work"
curl -fLO https://origin.pfultd.com/downloads/ss/sshinst/w-410/WinSSHOfflineInstaller_4_1_0.exe
python3 "$helper" WinSSHOfflineInstaller_4_1_0.exe
sha256sum 1300i_0D12.nal
```

## Install for this user

From the same directory, configure a dedicated SANE search path.
This limits the test to the epjitsu backend and leaves /etc untouched.

```bash
config="$HOME/.local/share/scansnap/sane"
install -Dm644 1300i_0D12.nal "$config/1300i_0D12.nal"
printf 'epjitsu\n' > "$config/dll.conf"
printf 'firmware %s/1300i_0D12.nal\nusb 0x04c5 0x128d\n' "$config" > "$config/epjitsu.conf"
```

In each new shell, set the variable before using scanimage or launching a scanner app.

```bash
export SANE_CONFIG_DIR="$HOME/.local/share/scansnap/sane"
scanimage -L
scanimage -A
```

## Optional system-wide installation

If the paths in the first check match, this single command from the extraction
directory makes the firmware available through Ubuntu's default configuration.
No custom environment variable is needed with this approach.

```bash
sudo install -Dm644 1300i_0D12.nal /usr/share/sane/epjitsu/1300i_0D12.nal
unset SANE_CONFIG_DIR
scanimage -L
```

## Observations on this S1300i

The two firmware copies under x86_comp and x64_comp matched byte for byte.
The file is 65,793 bytes. These SHA-256 values identify the files tested here,
not independently published manufacturer signatures.

```text
176b61dd3c122c6766b2bcf78788bd03a5c1945de5d11eb392fb1b5d805057a9  WinSSHOfflineInstaller_4_1_0.exe
cbea48c6cee675c2ea970944b49b805d665ee659f753a50b83c176973f507591  1300i_0D12.nal
```

SANE reported ADF Front, ADF Back and ADF Duplex. Modes are Lineart,
Gray and Color. The exposed range is 50–600 dpi. Defaults are 300 dpi,
Lineart, ADF Front and a fixed 292.062 mm page height. Set page height to
0 for automatic length detection. Device numbers can change on reconnect.

The hardware sensors are scan, page-loaded, top-edge, cover-open and
power-save. There is no dedicated double-feed sensor in the option list.

## Test the button without scanning

From this repository, run the following and press the button once.

```bash
SANE_CONFIG_DIR="$HOME/.local/share/scansnap/sane" python3 monitor.py
```

Look for scan changing from 0 to 1. The monitor polls the SANE options
every 100 ms. Stop with Ctrl+C before starting another scanner client.

One physical press produced scan 0 → 1 → 0 on this unit. The power-save
sensor also changed to 1 shortly afterward. No images were acquired.
Duplex output, automatic length detection and recovery after opening the
cover still need testing with paper.

## Duplex acquisition tests

On this installation, scanimage with --page-height 0 and --format=png
aborted on the first side with libpng reporting "No IDATs written into file".
The .png.part file was invalid. The scanner briefly disappeared from SANE,
then became accessible again with top-edge active. Treat partial files as
incomplete and check the paper path before retrying.

Working command for two sheets in a fresh directory, with SANE_CONFIG_DIR
set as above. Request a fifth side to exercise the empty feeder.

```bash
umask 077
scanimage --source 'ADF Duplex' --mode Color --resolution 300 \
  --page-width 210 --page-height 0 --format=pnm \
  --batch='side-%02d.pnm' --batch-count=5 -v
```

All four RGB images decoded. Both pairs came out front then back,
2480 × 3588 and 2480 × 3738 respectively. Auto height leaves extra
border, especially on the reverse. The fifth request returned status 7
(NO_DOCS) and both page-loaded and top-edge cleared. Treat that as
normal batch completion after successful captures. These test sheets
were upside down. The fourth side showed bleed-through and folds.

## Interrupted duplex batch

Opening the chute as the second sheet started caused sane_read to return
status 9 (I/O error). A separate scanimage -A reported cover-open=yes.
The batch summary counted three sides, including the failed one. Only
two files existed. Both decoded and matched the first sheet from the
uninterrupted run. Count validated, complete duplex pairs before resuming.
Check the sensors after an I/O error because status 9 alone is ambiguous.

After clearing the path, closing the chute and reloading only the second
sheet, run in the same directory with sides 01 and 02 already saved
and no files numbered 03 or higher.

```bash
scanimage --source 'ADF Duplex' --mode Color --resolution 300 \
  --page-width 210 --page-height 0 --format=pnm \
  --batch='side-%02d.pnm' --batch-start=3 --batch-count=3 -v
```

The new process saved sides 03 and 04, then returned 7 (empty feeder).
No power cycle was needed. Comparing grayscale thumbnails against the
uninterrupted scan showed all four sides matched in order. This tests a
manual cover interruption. A mechanical jam or undetected double feed
may still require the operator to review the last completed sheet.
