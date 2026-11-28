# D11_H BLE label printer toolkit

A Python library, a command-line tool and a web-based label editor for the **Niimbot D11_H** thermal label printer (300 dpi, 12–15 mm labels, Bluetooth LE). They talk to the printer directly over BLE, with no phone app and no account.

**▶ Try the editor in your browser: https://michaelmil.github.io/niimbot-d11h/** (Chrome or Edge on Android, Windows, macOS or Linux; it connects to the printer over Web Bluetooth.) The Bluetooth protocol was confirmed and documented by testing against the device.

<p align="center">
  <img src="docs/images/device-d11h.png" width="200" alt="Niimbot D11-series printer">
  &nbsp;&nbsp;
  <img src="docs/images/webtool-overview.png" width="560" alt="Label Studio web tool">
</p>

| | |
|---|---|
| 🐍 **[Python library & CLI](docs/python-library.md)** | `with Printer() as p: p.print_text("Hello")`: text, images, printer and roll info |
| 🖥️ **[Label Studio web tool](docs/webtool.md)** | browser editor with emoji, live date/time fields, QR codes and barcodes, templates, batch printing from a list, images, saved labels, roll status. Runs [online](https://michaelmil.github.io/niimbot-d11h/) over Web Bluetooth or through `webui.py`, phones included |
| 🔬 **[Protocol & reverse engineering](docs/protocol.md)** | how it was worked out, packet format, commands, print sequence, cloud lookup |
| 🛠️ **[Troubleshooting](docs/troubleshooting.md)** | beeping, "not found", cut-off edges, … |
| 🎞️ **[Presentation (PDF)](docs/presentation.pdf)** | 19 slides: how we got control of the device, and what was built. Also as editable [PowerPoint](docs/presentation.pptx) (with speaker notes) and [HTML](docs/presentation.html) (open locally; arrow keys to navigate) |

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

.venv/bin/python niimbot.py info                 # printer + loaded roll
.venv/bin/python niimbot.py text "Hello 👋"       # print a label
.venv/bin/python webui.py                         # web tool at http://localhost:8000
.venv/bin/python webui.py --host 0.0.0.0          # …also reachable from phones on your network
```

No Python needed for the web tool: the [online version](https://michaelmil.github.io/niimbot-d11h/) talks to the printer straight from Chrome or Edge. On an iPhone, use the server or the Bluefy browser (iOS browsers have no Web Bluetooth).

> ⚠️ **Don't pair the printer** in your system's Bluetooth settings. A bonded D11_H goes into a connect/disconnect loop and keeps beeping. The tools connect unpaired.

## The hardware

| | |
|---|---|
| Model | Niimbot **D11_H** (`D11_H-I303010746`) |
| Firmware / hardware | 10.52 / 10.25 |
| Resolution | 300 dpi (11.8 dots/mm), printhead 178 dots ≈ 15 mm |
| Bluetooth | BLE `CC:80:18:01:07:46` (used) + classic twin `0C:80:18:46:07:01` (ignored) |
| GATT | service `e7810a71-73ae-499d-8c15-faa9aef0c3f2`, characteristic `bef8d6c9-9c21-4c9e-b632-bd58c1009f9f` |
| Roll in use | T12\*40-155WHITE: 40 × 12 mm gap labels, RFID barcode `01222281`, 186 per roll |
| Density | 1–5 (default 3) |

## What was built

1. **Protocol identification**: GATT enumeration through BlueZ, read-only probing, decoding the info, RFID and heartbeat replies ([§1](docs/protocol.md#1-the-investigation-step-by-step)).
2. **`niimbot.py`**: synchronous Python driver plus CLI:
   - finds the printer automatically
   - prints text and images at the right size and orientation
   - reads battery, firmware and roll status
   - looks up label sizes by roll barcode, with a cache
3. **Calibration on paper**: test labels and a ruler established the rotation, the printable area and the 1 mm margin.

   <img src="docs/images/calibration-ruler.png" width="380" alt="Calibration ruler label">
4. **Connection fixes**:
   - removed the stale pairing that caused the beeping
   - skip the classic-Bluetooth twin
   - match the printer even though its advertisement has no service UUID
5. **Niimbot cloud lookup**: roll barcode → name, size, printable area and compatible printers.
6. **Label Studio** ([`webui.py`](webui.py) + [`static/index.html`](static/index.html)):
   - WYSIWYG editor with emoji and live fields (`{time}`, `{date+7}`, `{n}`…)
   - QR codes and barcodes (Code 128, EAN-13), templates, batch printing from a list
   - images, saved designs, dark mode, phone layout
   - printer and roll panels
   - two connection paths: **Direct Bluetooth** ([`static/niimbot-ble.js`](static/niimbot-ble.js), a JavaScript port of the driver, published on GitHub Pages) or **via the server**
7. **Button investigation**: the printer's button isn't reported over BLE, so it can't trigger actions on the PC ([§1.9](docs/protocol.md#19-the-button-negative-result)).

## Project layout

```text
ble_printer/
├── niimbot.py          # library + CLI
├── webui.py            # web tool server (stdlib only)
├── static/index.html   # web tool front-end (no external dependencies)
├── static/niimbot-ble.js  # Web Bluetooth driver (direct mode, GitHub Pages)
├── static/codes.js        # QR code, Code 128 and EAN-13 encoders
├── .github/workflows/pages.yml  # publishes static/ + docs/ to GitHub Pages
├── requirements.txt    # bleak, pillow
├── CHANGELOG.md        # web tool versions (shown on the page)
└── docs/
    ├── protocol.md         # reverse engineering + protocol reference
    ├── python-library.md   # library & CLI guide
    ├── webtool.md          # web tool guide
    ├── troubleshooting.md
    ├── presentation.html   # slide deck (open in a browser, ← → to navigate)
    ├── presentation.pdf    # same deck as PDF (viewable on GitHub)
    ├── presentation.pptx   # same deck as editable PowerPoint, with speaker notes
    └── images/             # screenshots, diagrams, test-label renders, device photo
```

## Images

| File | What it shows |
|---|---|
| `device-d11h.png` | Official Niimbot product photo of the D11 series, from Niimbot's public device list. Replace it with your own photo if you like |
| `webtool-*.png` | Label Studio screenshots (light and dark, panels, menus, views) |
| `test-label-*.png`, `calibration-ruler.png` | The exact bitmaps printed during calibration |
| `sent-bitmap-rotated.png` | A label as actually sent: rotated 90°, rows across the printhead |
| `cli-text-example.png` | CLI `--preview` output |
| `*.svg` | Architecture, packet format, print sequence, orientation and label-geometry diagrams |

## Credits

The basic Niimbot packet framing is documented by the community projects [NiimBlue](https://printers.niim.blue/) and `niimprint`. Their notes on the Niimbot cloud API were used for the label lookup. Everything here was checked against this D11_H.

## License

[MIT](LICENSE) © 2026 MichaelMil. This covers the code, docs, diagrams and screenshots. `docs/images/device-d11h.png` is Niimbot's product photo and remains theirs. "Niimbot" is a trademark of its owner; this project is not affiliated with Niimbot.
