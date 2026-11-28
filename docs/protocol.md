# Reverse engineering the D11_H protocol

This document covers how the Niimbot D11_H's Bluetooth protocol was worked out on this machine, and gives the resulting protocol reference used by [`niimbot.py`](../niimbot.py).

> **Credit where it's due:** the basic Niimbot packet format was already documented by the community, in [NiimBlue](https://printers.niim.blue/) and the `niimprint` project. The work here was identifying the device, confirming that protocol against *this* printer (firmware 10.52), and filling in the gaps the generic descriptions get wrong for the D11_H: response codes, the print-start format, orientation, printable area, pairing behaviour and the cloud label lookup.

<p align="center"><img src="images/device-d11h.png" width="260" alt="Niimbot D11-series printer"></p>

---

## 1. The investigation, step by step

### 1.1 Find the device

BlueZ already knew the printer, and it appeared **twice** under the same name:

```text
$ bluetoothctl devices
Device 0C:80:18:46:07:01 D11_H-I303010746
Device CC:80:18:01:07:46 D11_H-I303010746
```

`bluetoothctl info` showed that they're two different radios:

| Address | Kind | Advertised services |
|---|---|---|
| `0C:80:18:46:07:01` | Classic BR/EDR, class `0x040680` (printer) | SDP, RFCOMM, **Serial Port (0x1101)**, PnP |
| `CC:80:18:01:07:46` | Bluetooth Low Energy | GAP, GATT, **vendor `e7810a71-73ae-499d-8c15-faa9aef0c3f2`** |

The BLE one is the side the official app uses. Later the printer itself confirmed the link: info key 13 returns `0C 80 18 46 07 01`, the classic twin's address.

### 1.2 Enumerate the GATT table

With the printer connected, the GATT tree can be read straight from BlueZ over D-Bus:

```text
$ busctl tree org.bluez | grep CC_80
/org/bluez/hci0/dev_CC_80_18_01_07_46/service0008/char0009
$ busctl get-property org.bluez …/service0008 org.bluez.GattService1 UUID
s "e7810a71-73ae-499d-8c15-faa9aef0c3f2"
$ busctl get-property org.bluez …/char0009 org.bluez.GattCharacteristic1 UUID Flags MTU
s "bef8d6c9-9c21-4c9e-b632-bd58c1009f9f"
as 4 "read" "write-without-response" "write" "notify"
q 244
```

There's a **single characteristic** for everything: commands are written to it, and responses arrive as notifications from it. The service UUID `e7810a71-…` is the well-known Niimbot one, which pointed straight at the community-documented framing.

### 1.3 Probe with read-only commands

Before printing anything, a small probe script sent only **query** commands and printed the raw replies. Nothing in it could feed paper or change settings. Raw output from the first session, decoded:

| Sent | Received | Meaning |
|---|---|---|
| `03` + `C1 [01]` (connect) | `C2 [03]` | handshake OK |
| `40 [01]` | `41 [03]` | density = 3 |
| `40 [02]` | `00 [01]` | print speed: not supported |
| `40 [03]` | `43 [01]` | label type = 1 (gap) |
| `40 [04]`, `[05]`, `[06]` | `00 [01]` | not supported (incl. language) |
| `40 [07]` | `47 [01]` | auto-shutdown setting = 1 |
| `40 [08]` | `48 [10 02]` | device type `0x1002` |
| `40 [09]` | `49 [04 1C]` | software version 1052 → **10.52** |
| `40 [0A]` | `4A [04]` | battery = **4/4** |
| `40 [0B]` | `4B "I303010746"` | serial number |
| `40 [0C]` | `4C [04 01]` | hardware version 1025 → **10.25** |
| `40 [0D]` | `4D [0C 80 18 46 07 01]` | classic-BT MAC address |
| `40 [0F]` | `4F [00 1A]` | unknown |
| `1A [01]` (RFID) | `1B [39 bytes]` | label roll (see §2.6) |
| `DC [01]` (heartbeat) | `DD [10 bytes]` | live status (see §2.7) |
| `A3 [01]` (print status) | `B3 [00 00 00 00 15 17 00 00]` | idle, page 0 |

Two rules fell out of this immediately:
- **Info responses** are `0x40 + key`.
- **Unsupported commands** reply with code `0x00`.

### 1.4 First print attempt, and the wrong response code

The first real print failed with `no response to command 0x21`. The generic rule "response = request + 1" is **wrong** for `SET_DENSITY` and `SET_LABEL_TYPE`: the D11_H replies with `0x31` and `0x33` (request + 0x10). After adding those two exceptions, the job ran and the printer reported `page=1, progress 100/100`.

### 1.5 Orientation and printable area, measured on paper

The printhead runs *across* the label, so the image has to be rotated before it's sent. To find the direction and the limits, test labels were printed and checked by hand:

| Test | What was sent | What came out | Conclusion |
|---|---|---|---|
| 1 | 40×12 mm, border on the very edge | text upright; **bottom and right border cut** | rotation (90°) correct; outermost pixels lost |
| 2 | 50×15 mm ruler (mm ticks along the top, numbered lines 8–14 mm across) | **10 → 50** visible; line **11** at the label edge | label ≈ 40 mm long; rows past the label end are dropped from the *left* side of the design; ≈ 11.5 mm printable across |
| 3 | 40×12 mm, border inset 1 mm | **all four sides printed** | 1 mm default margin is safe |

<p align="center">
  <img src="images/test-label-fullbleed.png" width="300" alt="Test 1: full-bleed border">
  <img src="images/calibration-ruler.png" width="330" alt="Test 2: calibration ruler">
  <img src="images/test-label-inset.png" width="300" alt="Test 3: inset border">
</p>

The Niimbot cloud data found later agrees on every point: `printDirection: 90`, a 38.7 × 11.4 mm `editableRegion` starting at (1, 0.3) mm, and `maxPrintWidth: 15` mm.

<p align="center"><img src="images/orientation.svg" width="760" alt="Orientation: design landscape, rotate 90°, send rows"></p>

### 1.6 Pairing makes it beep, and the classic twin

After the printer was restarted, every connection attempt **timed out while the printer beeped repeatedly**, "like it disconnected and reconnected". The cause was that the printer was stored as *paired/bonded* in BlueZ. BlueZ tried to encrypt the link with old keys, the printer refused, and the link dropped and came back up over and over. **Removing the bond** (`bluetoothctl remove CC:80:18:01:07:46`) fixed it for good. The D11_H needs no pairing.

A second failure, `org.bluez.Error.NotAvailable: br-connection-profile-unavailable`, came from a name-only scan filter picking the **classic twin** (`0C:80:…`).

### 1.7 Advertisements without a service UUID

Once unpaired, the printer was suddenly "not found", even though it was advertising at −49 dBm. Its advertisement **doesn't contain the service UUID**. Earlier scans had only shown it because BlueZ had cached the UUID from the old pairing. The final matcher in `_is_printer_ble()`:
1. accepts the device if the service UUID is present;
2. otherwise requires a Niimbot-style name **and** rejects classic entries, which have a `Class` property or the Serial Port UUID.

### 1.8 Label sizes from the RFID tag and the cloud

Each roll has an RFID tag, which the printer reads and returns over `0x1A`. The tag holds a **barcode** (`01222281`), a serial, the total and used counts and the label type, but **no dimensions**. The official app maps barcode → size through Niimbot's cloud. That endpoint is listed on the [NiimBlue cloud page](https://printers.niim.blue/other/niimbot-cloud/), and a test request confirmed the response format (§3).

### 1.9 The button (negative result)

The goal was to find out whether the printer's button could trigger actions on the PC. A listener logged every incoming packet and polled the heartbeat twice a second for 35 s while the button was pressed several times:
- **no unsolicited packets** arrived;
- the only heartbeat byte that changed (byte 1 counting from 0, `0x6E`–`0x79`) drifted on a slow ~10 s cycle, so it's a sensor reading, not the button.

**The button is handled inside the printer and isn't reported over BLE.**

---

## 2. Protocol reference

### 2.1 Transport

| | |
|---|---|
| Service | `e7810a71-73ae-499d-8c15-faa9aef0c3f2` |
| Characteristic | `bef8d6c9-9c21-4c9e-b632-bd58c1009f9f` (read, write, write-without-response, notify) |
| MTU | 244 negotiated (bleak must call `_acquire_mtu()` on BlueZ, otherwise it assumes 23) |
| Direction | host writes packets; printer answers via notifications on the same characteristic |
| Pairing | **none**. A stale bond causes a connect/disconnect loop |

Packets longer than MTU − 3 are written *with* response; shorter ones without. Incoming notifications may split or join packets, so `_PacketReader` re-frames them using the `55 55` header and the length byte.

### 2.2 Packet framing

<p align="center"><img src="images/packet-format.svg" width="760" alt="55 55 | CMD | LEN | DATA | XOR | AA AA"></p>

```python
def encode_packet(cmd, data=b""):
    checksum = cmd ^ len(data)
    for b in data:
        checksum ^= b
    return bytes((0x55, 0x55, cmd, len(data))) + data + bytes((checksum, 0xAA, 0xAA))
```

The CONNECT packet alone is sent with an extra leading `0x03` byte.

### 2.3 Commands

| Cmd | Name | Request data | Response | Response data |
|---|---|---|---|---|
| `0x01` | PRINT_START | `copies:u16 BE, 00 00 00 00, 00` (7 bytes) | `0x02` | `01` = OK |
| `0x03` | PAGE_START | `01` | `0x04` | `01` |
| `0x13` | SET_PAGE_SIZE | `rows:u16, cols:u16, copies:u16` | `0x14` | `01` |
| `0x15` | SET_QUANTITY | `copies:u16` (older-model alternative, unused) | `0x16` | `01` |
| `0x1A` | GET_RFID | `01` | `0x1B` | see §2.6 |
| `0x21` | SET_DENSITY | `1..5` | **`0x31`** | `01` |
| `0x23` | SET_LABEL_TYPE | see `LabelType` | **`0x33`** | `01` |
| `0x40` | GET_INFO | `key` (§2.5) | `0x40+key` | value |
| `0x84` | EMPTY_ROW | `row:u16, repeat:u8` | none | |
| `0x85` | BITMAP_ROW | `row:u16, c0, c1, c2, repeat:u8, bits…` | none | |
| `0xA3` | PRINT_STATUS | `01` | `0xB3` | `page:u16, progress1, progress2, …` |
| `0xC1` | CONNECT | `01`, packet prefixed with `03` | `0xC2` | `03` |
| `0xDC` | HEARTBEAT | `01` | `0xDD` | 10 bytes, see §2.7 |
| `0xE3` | PAGE_END | `01` | `0xE4` | `01` when accepted (retry until then) |
| `0xF3` | PRINT_END | `01` | `0xF4` | `01` |
| — | (error) | | `0xDB` | printer error |
| — | (unsupported) | | `0x00` | |

### 2.4 Print job sequence

<p align="center"><img src="images/print-sequence.svg" width="640" alt="Print sequence diagram"></p>

1. `SET_DENSITY`, then `SET_LABEL_TYPE`
2. `PRINT_START` (7-byte form, with the total number of copies)
3. `PAGE_START`, then `SET_PAGE_SIZE(rows, cols, copies)`
4. stream every row as `BITMAP_ROW` / `EMPTY_ROW` (no responses; ~5 ms gap)
5. `PAGE_END`, repeated until it returns `01`
6. poll `PRINT_STATUS` until `page == copies`
7. `PRINT_END` (always sent, even after an error, so the printer isn't left mid-job)

### 2.5 Image encoding

- The design is landscape (length × width), e.g. 472 × 142 px for 40 × 12 mm at 300 dpi. It's **rotated 90° counter-clockwise** before sending, so each *row* runs across the label and has `cols ≤ 178` dots (printhead width ≈ 15 mm).
- Each row is packed MSB-first with **1 = black (burn)**.
- `BITMAP_ROW` header: `row:u16 BE`, three black-pixel counts (the row split into thirds of the printhead, each capped at 255), then `repeat`.
- Identical consecutive rows are merged with `repeat` (up to 255), and all-white rows become a 3-byte `EMPTY_ROW`. For a 40 × 12 mm text label this cuts 472 rows down to 158–305 packets ("Spices / Cumin" → 158, "Hello world" → 225, "Best before 12/05/2026" → 305).

<p align="center"><img src="images/sent-bitmap-rotated.png" width="160" alt="The rotated bitmap that is actually sent"></p>

### 2.6 Info keys (`0x40`)

| Key | Name | D11_H value | Encoding |
|---|---|---|---|
| 1 | density | `03` | u8 |
| 2 | print speed | unsupported | |
| 3 | label type | `01` | u8 (`LabelType`) |
| 6 | language | unsupported | |
| 7 | auto-shutdown | `01` | u8 (setting index) |
| 8 | device type | `10 02` | u16 |
| 9 | software version | `04 1C` | u16 / 100 → 10.52 |
| 10 | battery | `04` | 0–4 bars |
| 11 | serial | `I303010746` | ASCII |
| 12 | hardware version | `04 01` | u16 / 100 → 10.25 |
| 13 | classic MAC | `0C 80 18 46 07 01` | 6 bytes |

### 2.7 RFID response (`0x1B`)

```text
881d0f887b141080 08 3031323232323831 10 505a3148423137343731303036313734 00ba 0021 01
└──── uuid ────┘ len └── "01222281" ─┘ len └──── "PZ1HB17471006174" ─────┘ total used type
                                                                            186   33  gap
```

`data[0] == 0` means no roll (or no tag). `remaining = total − used`.

### 2.8 Heartbeat (`0xDD`, 10 bytes)

Example: `1f 72 00 63 00 63 32 4b 01 04` (bytes numbered from 0). Byte 1 drifts slowly (a sensor), bytes 2–5 hover around 100, byte 8 is `01` (lid closed) and byte 9 is battery bars. **No byte reacts to the button.**

---

## 3. Niimbot cloud label lookup

```http
POST https://print.niimbot.com/api/template/getCloudTemplateByOneCode
Content-Type: application/json
niimbot-user-agent: AppVersionName/999.0.0

{"oneCode": "01222281"}
```

The fields that matter (`code: 1` means success):

```jsonc
{
  "code": 1,
  "data": {
    "name": "T12*40-160白色B款",
    "names": [{ "languageCode": "en", "name": "T12*40-155WHITE" }, …],
    "width": 40, "height": 12,          // mm: label length x width
    "rotate": 90, "paperType": 1,
    "editableRegion": [{ "x": 1, "y": 0.3, "width": 38.7, "height": 11.4, "isMain": true }],
    "profile": { "machineName": "D41,D11,…,D11_H,D61,Hi-D110" }
  }
}
```

<p align="center"><img src="images/label-geometry.svg" width="720" alt="Label geometry: 40x12 mm with 38.7x11.4 printable"></p>

Caveat: almost any barcode returns *some* label. `00000000` returns a 75×120 mm roll for a B3S. So `LabelSpec.compatible` checks that `D11_H` appears in `machineName`, and the tools warn when it doesn't. Only the barcode is sent, and results are cached in `~/.cache/niimbot/labels.json`.

The public device list (`oss-print.niimbot.com/…/devices.json`) has the D11_H record that confirms the hardware limits: `paccuracyName: 300` (dpi), `printDirection: 90`, `maxPrintWidth: 15`, density `1–5` (default 3), `paperType: 1,5` (gap, transparent).
