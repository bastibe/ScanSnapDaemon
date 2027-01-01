# S1300i hardware notes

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

Quit ScanSnap before running these tests. For the per-user setup, run
`export SANE_CONFIG_DIR="$HOME/.local/share/scansnap/sane"` first.

## Duplex acquisition tests

On this installation, scanimage with --page-height 0 and --format=png
aborted on the first side with libpng reporting "No IDATs written into file".
The .png.part file was invalid. The scanner briefly disappeared from SANE,
then became accessible again with top-edge active. Treat partial files as
incomplete and check the paper path before retrying.

Working command for two sheets in a fresh directory, with the SANE configuration above. Request a fifth side to exercise the empty feeder.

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
