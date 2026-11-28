# `niimbot.py`: Python library and CLI

A single-file, synchronous Python driver for the Niimbot **D11_H** (300 dpi) Bluetooth LE label printer. It runs bleak's asyncio loop in a background thread, so you can call it like ordinary blocking code.

```python
from niimbot import Printer

with Printer() as p:                       # finds "D11_H-…" automatically
    print(p.info())                        # battery, firmware, loaded roll
    p.print_text("Hello world")            # size detected from the roll
    p.print_image("logo.png", copies=2, density=4)
```

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt      # bleak>=3.0, pillow>=10
```

You need Linux with BlueZ (tested with BlueZ 5.72, bleak 3.1, Python 3.13).

> **Don't pair the printer** in your Bluetooth settings. A bonded D11_H goes into a connect/disconnect loop (it keeps beeping). See [troubleshooting](troubleshooting.md).

## Command line

```bash
.venv/bin/python niimbot.py info
.venv/bin/python niimbot.py text "Hello" [--size auto|40x12] [--density 1-5] [--copies N] [--font F.ttf] [--font-size PX]
.venv/bin/python niimbot.py image logo.png [--size auto|40x12] [--density 1-5] [--copies N]
.venv/bin/python niimbot.py text "Spices\nCumin" --preview out.png   # render only, no printer needed
```

Global options: `--address CC:80:18:01:07:46` (skip auto-detection) and `--offline` (no cloud label lookup).

```text
$ .venv/bin/python niimbot.py info
address:   CC:80:18:01:07:46
serial:    I303010746
firmware:  10.52  hardware: 10.25
battery:   4/4
density:   3  label type: GAP
labels:    146 left of 186 (barcode 01222281, serial PZ1HB17471006174)
label:     T12*40-155WHITE  40x12 mm (cloud)
printable: 38.7x11.4 mm at (1, 0.3)
```

<p align="center"><img src="images/cli-text-example.png" width="380" alt="Preview of 'Spices / Cumin' rendered by the CLI"></p>

## Coordinates and sizes

- You always design **landscape**: `(length_mm, width_mm)`, e.g. `(40, 12)` → 472 × 142 px at 300 dpi.
- The library rotates the image 90° (`Printer(rotate=90)`) before sending. The width across the label can be at most **178 px (≈ 15 mm)**.
- `size_mm="auto"` (the default) reads the roll's RFID barcode and resolves the size in this order:
  1. `KNOWN_LABELS` (your manual overrides),
  2. the cache in `~/.cache/niimbot/labels.json`,
  3. the Niimbot cloud (only the barcode is sent),
  4. `DEFAULT_LABEL_MM = (40, 12)`.
- Text and images keep a default **1 mm margin**. The printer loses the outermost ~0.3 mm.

```python
import niimbot
niimbot.KNOWN_LABELS["01222281"] = (40, 12)   # offline override for a roll barcode
```

## API reference

### `Printer(address=None, *, name_prefix="D11_H", timeout=20.0, rotate=90, cloud_lookup=True)`

Use it as a context manager, or call `connect()` / `close()` yourself. Each method is thread-safe; one lock serialises access to the printer.

| Member | Description |
|---|---|
| `connect()` / `close()` | Scan (8 s), connect with up to 3 attempts, negotiate the MTU, handshake |
| `connected` | `True` while the BLE link is up |
| `address` | MAC address once found |
| `info() → PrinterInfo` | serial, versions, battery, density, label type, RFID |
| `battery → int` | 0–4 |
| `serial → str` | |
| `rfid() → RfidInfo \| None` | barcode, serial, total, used, remaining, type |
| `label() → LabelSpec \| None` | loaded roll resolved to size / printable area |
| `label_size() → (l, w) \| None` | |
| `heartbeat() → bytes` | raw 10-byte status |
| `print_status() → PrintStatus` | page, progress |
| `get_info(key) → bytes` | raw `0x40` query (`InfoKey`) |
| `print_text(text, size_mm="auto", *, font=None, font_size=None, margin_mm=1.0, copies=1, density=3, …)` | auto-fit text, centred |
| `print_image(image, size_mm="auto", *, margin_mm=1.0, copies=1, density=3, label_type=LabelType.GAP, dither=True, timeout=60)` | `image` is a path or PIL image. `size_mm=None` sends the pixels as-is |
| `listeners` | list of callables, each receiving every incoming `Packet` (they run on the BLE thread) |

### Module functions

| Function | Description |
|---|---|
| `scan(timeout=5.0) → [{address, name, rssi}]` | advertising Niimbot printers, strongest first (a connected printer doesn't advertise) |
| `lookup_label(barcode, *, cloud=True, timeout=5.0) → LabelSpec \| None` | barcode → size, without a printer |
| `render_text(text, size_mm=(40,12), *, font=None, font_size=None, margin_mm=1.0, align="center") → Image` | 1-bit label art |
| `prepare_image(image, size_mm=(40,12), *, margin_mm=1.0, dither=True, threshold=128) → Image` | fit, flatten transparency, convert to 1-bit |
| `label_canvas(size_mm)`, `mm_to_px(mm)` | helpers (300 dpi) |
| `encode_packet(cmd, data) → bytes` | raw protocol framing |

### Data classes and enums

- `PrinterInfo(serial, software_version, hardware_version, battery, density, label_type, device_type, rfid)`
- `RfidInfo(uuid, barcode, serial, total, used, label_type)` + `.remaining`
- `LabelSpec(barcode, length_mm, width_mm, name, printable_mm, printers, source)` + `.size_mm`, `.compatible`
- `PrintStatus(page, progress1, progress2)`
- `Cmd`, `InfoKey`, `LabelType` (`GAP=1, BLACK_MARK=2, CONTINUOUS=3, PERFORATED=4, TRANSPARENT=5`)
- `PrinterError`: no response, printer error (`0xDB`), not found, and similar failures

## Recipes

**Your own drawing with Pillow**

```python
from PIL import ImageDraw, ImageFont
from niimbot import Printer, label_canvas

img = label_canvas((40, 12))                     # 472 x 142, white, mode "1"
d = ImageDraw.Draw(img)
d.rectangle([12, 12, img.width - 13, img.height - 13], outline=0, width=4)
d.text((236, 71), "Shelf B3", fill=0, anchor="mm",
       font=ImageFont.truetype("DejaVuSans-Bold.ttf", 70))
with Printer() as p:
    p.print_image(img, size_mm=None)             # already at label size
```

**Date-stamped labels**

```python
import datetime
from niimbot import Printer
with Printer() as p:
    p.print_text(f"Opened\n{datetime.date.today():%d %b %Y}")
```

**Watch everything the printer sends**

```python
with Printer() as p:
    p.listeners.append(lambda pkt: print(hex(pkt.cmd), pkt.data.hex()))
    p.heartbeat()
```

**Check a roll barcode without a printer**

```python
from niimbot import lookup_label
spec = lookup_label("01222281")
print(spec.name, spec.size_mm, spec.printable_mm, spec.compatible)
# T12*40-155WHITE (40.0, 12.0) (1, 0.3, 38.7, 11.4) True
```

## How a print works internally

`print_image()` → `prepare_image()` (fit, margin, 1-bit) → rotate 90° → `_print()`:
density → label type → print start → page start → page size → row packets (RLE-merged) → page end → poll status → print end.

The full byte-level description is in [protocol.md](protocol.md).
