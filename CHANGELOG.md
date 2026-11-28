# Changelog

Versions of Label Studio (the web tool). The number is shown next to the title on the page. On GitHub Pages it is followed by the build (commit and date) in the tooltip.

## 1.3.0 (2026-11-28)

- **QR codes and barcodes**: QR (levels L/M/Q/H, any text), Code 128 and EAN-13 elements, drawn in whole printer dots, with a module-size readout and a warning when too small to scan. Fields work inside codes. Encoders in `static/codes.js`, verified with the zxing reader.
- **Templates**: name tag, food use-by, storage box, cable flag, Wi-Fi QR, link QR, asset tag, date stamp, return address, names from a list.
- **Batch printing**: one label per line of a list, with `{list}` / `{list:N}` fields for columns, a preview stepper and a Stop button.
- **Reconnecting** (Direct Bluetooth): Reconnect and Print reuse the chosen printer without the dialog, a dropped printer reconnects when it's back, and browsers that remember devices reconnect on page load.

## 1.2.0 (2026-11-28)

- Version number in the header, with the build stamp (commit and date) as a tooltip, linking here.
- The driver script is loaded with the build stamp in its URL, so phones pick up new versions instead of a cached copy.

## 1.1.1 (2026-11-28)

- **Fix:** Direct Bluetooth printed only the right-hand part of the label. The browser sent rows faster than the printer could take them; it now pauses 10 ms after every row, like `niimbot.py`. Tunable with `?delay=<ms>` in the page URL.

## 1.1.0 (2026-11-28)

- **Direct Bluetooth**: the browser connects to the printer itself over Web Bluetooth (`static/niimbot-ble.js`, a JavaScript port of the driver with byte-identical packets). Works in Chrome / Edge on Android, Windows, macOS and Linux, and Bluefy on iOS.
- Published on GitHub Pages: https://michaelmil.github.io/niimbot-d11h/
- **Direct Bluetooth / Via server** switch when the page is served by `webui.py`.
- Phone layout: single column in working order, touch editing.
- Roll lookup in the browser (Niimbot cloud), cached in local storage.
- Warning when connecting to a Niimbot model other than the D11_H.
- `webui.py --host 0.0.0.0` prints the address to open on a phone.

## 1.0.0 (2026-11-27)

- Label Studio via `webui.py`: WYSIWYG editor, emoji, live fields, images, saved designs, dark mode, printer and roll panels.
- `niimbot.py` library and CLI, Niimbot cloud label lookup.
- Documentation, protocol write-up and presentation.
