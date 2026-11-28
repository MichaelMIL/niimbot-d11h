# Label Studio: the web tool

A local web app for designing and printing labels on the D11_H. The browser does all the rendering, so what you see is exactly what gets printed. A small Python server ([`webui.py`](../webui.py)) passes jobs to the printer through [`niimbot.py`](../niimbot.py).

![Label Studio overview](images/webtool-overview.png)

## Run it

```bash
.venv/bin/python webui.py                 # http://localhost:8000
.venv/bin/python webui.py --port 9000     # another port
.venv/bin/python webui.py --host 0.0.0.0  # reachable from your LAN (no auth, so trusted networks only)
.venv/bin/python webui.py --offline       # no Niimbot cloud label lookup
```

Then open the page, press **Scan** (or leave it on *Auto-detect*), and press **Connect**.

> The screenshots were taken live with the printer connected (serial I303010746, roll T12\*40-155WHITE, battery 3/4, 145 of 186 labels left). The example label designs and saved-label list were set up for the screenshots.

## The three columns

### Printer and loaded labels

<img src="images/webtool-printer-panel.png" width="340" align="right" alt="Printer and loaded labels panels">

- **Printer**: scan for nearby Niimbot printers (strongest signal first) or auto-detect the D11_H, then connect or disconnect. ↻ re-reads everything.
- **Battery, serial, firmware, address**: refreshed every ~15 s while connected.
- **Loaded labels**: read from the roll's RFID tag and the Niimbot cloud:
  - name and size (`T12*40-155WHITE`, 40 × 12 mm)
  - **remaining / total** labels with a progress bar
  - label type, printable area and barcode
  - a warning if the roll isn't listed for the D11_H
- **Saved labels**: name and save the current design, click a saved one to load it, ✕ to delete. Designs are stored in your browser's local storage.

<br clear="right">

### Editor

| | |
|---|---|
| **＋ Text** | new text element; edit it in the right-hand panel (multi-line works) |
| **😀 Emoji** | picker with 134 common emoji, plus a box to paste *any* emoji |
| **⏱ Fields** | insert live fields (see below) at the cursor |
| **🖼 Image** | add a picture; you can also **drag-and-drop** or **paste** one |
| **▢ Frame** | border around the label |
| **Size** | *Loaded roll* (auto), presets from 22×12 to 75×12 / 50×15, or custom |
| **As printed / Original** | 1-bit preview at 300 dpi, or the colour design |

On the label: **drag** to move, drag the **corner handle** to resize, and elements snap to the centre lines (pink guides). **Double-click** text to edit it. The dashed blue rectangle is the roll's printable area.

<p align="center">
  <img src="images/webtool-view-printed.png" width="420" alt="As printed view">
  <img src="images/webtool-view-original.png" width="420" alt="Original view">
</p>

### Element properties and print

<img src="images/webtool-properties.png" width="300" align="right" alt="Element properties">

- **Text**: content, font (Sans, Noto, DejaVu, Condensed, Liberation, Serif, Mono), bold, italic, alignment, size (px and mm). **Fit** picks the largest size that fits and centres the text.
- **Emoji**: *Sharp* (black/white threshold) or *Shaded* (dithered). Emoji inside text are drawn on their own layer, so the words stay crisp while the emoji keep their shading.
- **Rendering**: *Sharp* with an adjustable threshold, or *Shaded* (Floyd–Steinberg dithering, the default for images).
- **↔ / ↕ Center**, **Invert** (white on black), **Duplicate**, **To front**, **Delete**.
- **Print**: copies, density 1–5 (remembered), and the counter's next value when the design uses `{n}`.

<br clear="right">

## Fields

<img src="images/webtool-fields.png" width="420" align="right" alt="Fields menu">

Fields are placeholders inside text. They update live in the preview and are filled in at the moment you print.

| Field | Example |
|---|---|
| `{time}` / `{time:s}` | 14:18 / 14:18:05 |
| `{date}` | 27/11/2026 (your browser's format) |
| `{iso}` | 2026-11-27 |
| `{weekday}` / `{weekday:short}` | Friday / Fri |
| `{date+3}`, `{date+7}`, `{date-1}`… | date shifted by N days (best-before) |
| `{iso+30}` | ISO date in 30 days |
| `{day}` `{month}` `{month:short}` `{year}` | 27 · November · Nov · 2026 |
| `{n}` / `{n:3}` | counter: 7 / 007 |

Any day offset works, not just the menu entries. With `{n}`, each copy is printed as its own job and the counter goes up by one per label.

<br clear="right">

## Emoji and images

<p align="center">
  <img src="images/webtool-emoji.png" width="330" alt="Emoji picker">
  <img src="images/webtool-image-frame.png" width="520" alt="Dithered image with frame and weekday field">
</p>

Emoji use your system's colour emoji font (Noto Color Emoji on this machine). Images are downscaled when added and shaded by default.

## Dark mode

The page follows your system theme.

![Dark mode](images/webtool-dark.png)

## Keyboard shortcuts

| Keys | Action |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>P</kbd> | print |
| <kbd>Ctrl</kbd>+<kbd>Z</kbd> / <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Z</kbd> (<kbd>Ctrl</kbd>+<kbd>Y</kbd>) | undo / redo |
| <kbd>Del</kbd> / <kbd>Backspace</kbd> | delete the selected element |
| Arrow keys (<kbd>Shift</kbd> = ×10) | nudge by 1 px |
| <kbd>Esc</kbd> | deselect, close menus |
| <kbd>Ctrl</kbd>+<kbd>V</kbd> | paste an image, or text as a fitted text element |

## HTTP API (`webui.py`)

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/status` | (add `?poll=1` to re-read battery and RFID) | `{connected, address, busy, info, label, error, model}` |
| GET | `/api/scan` | | `{printers: [{address, name, rssi}]}` |
| POST | `/api/connect` | `{address}` (empty = auto) | status |
| POST | `/api/disconnect` | `{}` | status |
| POST | `/api/refresh` | `{}` | status |
| POST | `/api/print` | `{png: "data:image/png;base64,…", copies, density}` | status |

The PNG must already be a black-and-white label at 300 dpi in landscape orientation. The server rotates and sends it without any further processing (`dither=False`). That makes scripting easy:

```bash
curl -X POST localhost:8000/api/connect -H 'Content-Type: application/json' -d '{"address":""}'
python3 - <<'EOF'
import base64, json, urllib.request
png = base64.b64encode(open("label.png", "rb").read()).decode()
req = urllib.request.Request("http://localhost:8000/api/print", method="POST",
      data=json.dumps({"png": png, "copies": 1, "density": 3}).encode(),
      headers={"Content-Type": "application/json"})
print(json.load(urllib.request.urlopen(req))["ok"])
EOF
```

## How it works

<p align="center"><img src="images/architecture.svg" width="760" alt="Browser → webui.py → niimbot.py → printer"></p>

1. Each element is drawn on its own off-screen canvas at label resolution.
2. Each layer is converted to 1-bit, using a threshold or Floyd–Steinberg dithering. Emoji and text are separate layers.
3. The layers are combined (inverted elements become white-on-black boxes) and the frame is added.
4. The result is shown scaled up without smoothing (*As printed*), or sent as a PNG to `/api/print`.

## Limits

- **One connection at a time.** While the web tool is connected, the CLI (and the phone app) can't reach the printer. Press *Disconnect* first.
- The printer **powers itself off** when idle. Wake it with the button, then reconnect.
- The **printer's button can't be read** over Bluetooth, so it can't trigger prints ([details](protocol.md#19-the-button-negative-result)).
- Saved designs live in **this browser's** local storage. They don't move between browsers and are lost if you clear site data.
