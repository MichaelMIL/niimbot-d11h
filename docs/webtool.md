# Label Studio: the web tool

A web app for designing and printing labels on the D11_H. The browser does all the rendering, so what you see is exactly what gets printed. It reaches the printer in one of two ways:

- **Direct Bluetooth**: the browser connects to the printer itself (Web Bluetooth, [`static/niimbot-ble.js`](../static/niimbot-ble.js)). No install needed: open **https://michaelmil.github.io/niimbot-d11h/** in Chrome or Edge, on a phone or a computer.
- **Via server**: a small Python server ([`webui.py`](../webui.py)) on a computer connects through [`niimbot.py`](../niimbot.py), and any browser on the network, iPhone included, can use the page.

![Label Studio overview](images/webtool-overview.png)

## Two ways to connect

| | Direct Bluetooth | Via server |
|---|---|---|
| Open | https://michaelmil.github.io/niimbot-d11h/ (or the server's page) | `http://<computer>:8000` |
| Needs | Chrome / Edge / Opera on Android, Windows, macOS, Linux or ChromeOS; [Bluefy](https://apps.apple.com/app/bluefy-web-ble-browser/id1492822055) on iPhone/iPad | a computer near the printer running `webui.py` |
| Doesn't work in | Firefox (any platform), Safari, and Chrome/Firefox **on iPhone** (all iOS browsers use Safari's engine) | (any browser works) |
| Printer picker | the browser's own Bluetooth dialog (**Choose printer…**) | **Scan** / *Auto-detect* |

When the page is served by `webui.py` *and* the browser supports Web Bluetooth, a **Direct Bluetooth / Via server** switch appears at the top of the Printer card (the choice is remembered). On GitHub Pages only Direct Bluetooth is available. Web Bluetooth only works on secure pages, meaning `https://` or `localhost`: opening the server's page as `http://192.168.x.x:8000` on a phone gives you *Via server* only.

<img src="images/webtool-phone.png" width="260" align="right" alt="Label Studio on a phone">

On narrow screens the page becomes a single column in working order: printer, editor, element, print, roll, saved labels. Dragging and resizing on the label work with touch.

Both paths send byte-identical packets: the JavaScript driver is a port of `niimbot.py` and was checked against it on the same label. The roll lookup also works in the browser, since the Niimbot cloud allows cross-origin requests, and results are cached in local storage. The page is tuned for the D11_H (300 dpi, 178-dot printhead). It warns you if you pick another Niimbot model, because most of those are 203 dpi.

<br clear="right">

## Run the server

```bash
.venv/bin/python webui.py                 # http://localhost:8000
.venv/bin/python webui.py --port 9000     # another port
.venv/bin/python webui.py --host 0.0.0.0  # reachable from phones on your LAN (no auth, so trusted networks only)
.venv/bin/python webui.py --offline       # no Niimbot cloud label lookup
```

Then open the page, press **Scan** (or leave it on *Auto-detect*), and press **Connect**. With `--host 0.0.0.0` the server prints the address to open on your phone, for example `http://192.168.1.20:8000`.

> The screenshots were taken live with the printer connected (serial I303010746, roll T12\*40-155WHITE, battery 3/4, 145 of 186 labels left). The example label designs and saved-label list were set up for the screenshots.

## The three columns

### Printer and loaded labels

<img src="images/webtool-printer-panel.png" width="340" align="right" alt="Printer and loaded labels panels">

- **Printer**: pick *Direct Bluetooth* or *Via server* (when both are available). Via server: scan for nearby Niimbot printers (strongest signal first) or auto-detect the D11_H. Direct: **Choose printer…** opens the browser's Bluetooth dialog. Then connect or disconnect. ↻ re-reads everything.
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
| **▦ Code** | QR code, Code 128 or EAN-13 barcode ([details](#qr-codes-and-barcodes)) |
| **📋 Templates** | ready-made layouts for the current label size ([list](#templates)) |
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
- **Code**: data (fields allowed), type, error-correction level (QR) or text under the bars (barcodes), width and height, plus the module size in printer dots, with a warning when it's too small to scan.
- **Print**: copies, density 1–5 (remembered), the counter's next value when the design uses `{n}`, and **☰ List…** for [batch printing](#batch-printing-from-a-list). During a multi-label run the button turns into **Stop**.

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
| `{list}` / `{list:2}` | the current line of the batch list / its 2nd column |

Any day offset works, not just the menu entries. With `{n}`, each copy is printed as its own job and the counter goes up by one per label.

<br clear="right">

## QR codes and barcodes

![QR code, templates and batch list](images/webtool-codes-templates.png)

**▦ Code** adds a QR code (links, Wi-Fi, any text including emoji and non-Latin scripts), a Code 128 barcode (letters and digits), or an EAN-13 product barcode (12 digits, check digit added; a 13th digit is verified). The encoders are in [`static/codes.js`](../static/codes.js), with no libraries. They were checked with the zxing barcode reader, including codes cut from rendered labels.

- Modules are drawn as whole printer dots, so codes stay sharp. The panel shows the module size: aim for **≥ 3 dots (0.25 mm)** for QR codes and **≥ 2 dots** for barcodes. Smaller is flagged as hard to scan.
- On a 12 mm label a QR code is about 10 mm square: up to ~50 characters at level M scan comfortably. For longer data use level L or a shorter link.
- The data can contain fields: `Box {n:3}` gives Box 001, Box 002…; `{list}` gives one code per list line.
- Invalid data (letters in an EAN-13, a wrong check digit) shows a crossed box and an error, and printing is refused until it's fixed.
- A Wi-Fi QR code uses `WIFI:T:WPA;S:<network>;P:<password>;;`.

## Templates

**📋 Templates** replaces the label with a ready-made layout, sized for the current label. Then edit the texts.

| Template | What's on it |
|---|---|
| Name tag | one big text |
| Food · use by | 🍲, "Leftovers", `Use by {date+3}` |
| Storage box | emoji + text |
| Cable flag | the same text on both halves, for wrapping around a cable |
| Wi-Fi QR | QR code to join a network, with its name |
| Link QR | QR code + caption |
| Asset tag | Code 128 barcode and `Asset #{n:4}`; the number goes up with each label |
| Date stamp | `{weekday}` over `{date}` |
| Return address | two left-aligned lines |
| Names from a list | `{list}`, with a sample list filled in |

## Batch printing from a list

Press **☰ List…** in the Print card and enter one label per line. Use `{list}` in a text or code for the whole line, or `{list:1}`, `{list:2}`… for columns. Columns are separated by commas, or by tabs when you paste from a spreadsheet. ◀ ▶ step the preview through the lines. **Print** then prints every line (× copies) and the button becomes **Stop**. The list is remembered in the browser.

```text
Alice,Room 1
Bob,Room 2
Charlie,Room 3
```

With `{list:1}` big and `{list:2}` small, that prints three name labels.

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
4. The result is shown scaled up without smoothing (*As printed*). When you print, it is either encoded in the browser and written over Web Bluetooth (direct), or sent as a PNG to `/api/print` (server).

## Limits

- **One connection at a time.** While one browser, the server, the CLI or the Niimbot app is connected, nothing else can reach the printer. Press *Disconnect* first. Switching the page from *Via server* to *Direct Bluetooth* disconnects the server for you.
- The printer **powers itself off** when idle. Wake it with the button, then reconnect.
- The **printer's button can't be read** over Bluetooth, so it can't trigger prints ([details](protocol.md#19-the-button-negative-result)).
- **Reconnecting** (Direct Bluetooth): the page keeps the chosen printer, so **Reconnect** and **Print** reconnect without the Bluetooth dialog, and a dropped printer is reconnected when it comes back. On browsers that remember Bluetooth devices between visits (Chrome with `chrome://flags/#enable-web-bluetooth-new-permissions-backend`), the page also reconnects to the last printer when it opens. Elsewhere, choose it once per visit.
- Saved designs live in **this browser's** local storage. They don't move between browsers and are lost if you clear site data.
