# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Printer **keeps beeping** whenever a script connects; connects time out | The printer is **paired/bonded** in BlueZ; stale keys cause a connect/disconnect loop | `bluetoothctl remove CC:80:18:01:07:46`. Never pair it; it doesn't need it |
| `printer not found … is it switched on?` | Printer asleep (auto power-off), or connected to another device (phone app, web tool, another script) | Press the button to wake it; close the Niimbot app; *Disconnect* in the web tool |
| `br-connection-profile-unavailable` | Connected to the **classic-Bluetooth twin** (`0C:80:18:46:07:01`) instead of the BLE side | Fixed in `_is_printer_ble()`; pass `--address CC:80:18:01:07:46` if it still happens |
| `no response to command 0x21` | A driver expecting response `cmd+1` for density | Fixed: density → `0x31`, label type → `0x33` |
| Edges of the design missing | Printing to the very edge; the printer loses ~0.3 mm | Keep the default 1 mm margin; stay inside the dashed printable area in the web tool |
| Start of a long design missing | Design longer than the label; extra rows are dropped | Use `--size auto` / *Loaded roll* |
| `label is N px across, printhead max is 178px` | Label wider than 15 mm | Pick a narrower size; check the orientation (length × width) |
| Label shows "unknown barcode" | Offline, or the barcode isn't in Niimbot's database | Add `KNOWN_LABELS["<barcode>"] = (length, width)` to `niimbot.py` |
| Wrong label-size warning | The cloud returned a label for another printer model | Check the roll; override with `KNOWN_LABELS` |
| Web page shows *Not connected* after a while | Printer powered off; the link dropped | Wake it and press *Connect*; printing reconnects automatically if the printer is reachable |
| *This browser can't reach Bluetooth printers* | Firefox, Safari, or any browser on iPhone/iPad; or the page was opened over plain `http://` from another machine | Use Chrome/Edge (Android, Windows, macOS, Linux), Bluefy on iOS, or *Via server* |
| No *Direct Bluetooth* option on the phone when using the server's page | `http://192.168.x.x` isn't a secure page, so the browser hides Web Bluetooth | Use *Via server*, or open https://michaelmil.github.io/niimbot-d11h/ for direct mode |
| Printer missing from the browser's Bluetooth dialog | Something else is connected (`webui.py`, the CLI, the Niimbot app), or it powered off | Disconnect the other side (switching the page to *Direct Bluetooth* frees the server); wake the printer |
| Chrome on Linux has no Web Bluetooth | Off by default on some builds | Enable `chrome://flags/#enable-experimental-web-platform-features`, or use the server |
| Server not reachable from the phone | Started without `--host 0.0.0.0`, a firewall, or a different Wi-Fi | Restart with `--host 0.0.0.0` and open the printed address; allow port 8000 (`sudo ufw allow 8000/tcp`) |

## Useful commands

```bash
bluetoothctl info CC:80:18:01:07:46          # Paired should be "no"
bluetoothctl devices Connected               # is something holding the printer?
.venv/bin/python -c "from niimbot import scan; print(scan())"
.venv/bin/python niimbot.py info
```
