"""Pythonic driver for the Niimbot D11_H (300 dpi) BLE label printer.

Synchronous facade over bleak (asyncio runs in a background thread):

    from niimbot import Printer

    with Printer() as p:                      # finds "D11_H-..." automatically
        print(p.info())
        p.print_text("Hello world")           # label size detected from the roll
        p.print_image("logo.png", copies=2)

CLI:
    python niimbot.py info
    python niimbot.py text "Hello" [--size auto|40x12] [--density 3] [--copies 1]
    python niimbot.py image logo.png [--size auto|40x12]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import struct
import threading
import urllib.request
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Iterator

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice
from PIL import Image, ImageDraw, ImageFont, ImageOps

SERVICE_UUID = "e7810a71-73ae-499d-8c15-faa9aef0c3f2"
CHAR_UUID = "bef8d6c9-9c21-4c9e-b632-bd58c1009f9f"
NAME_PREFIX = "D11_H"

DPI = 300
PRINTHEAD_PX = 178          # max dots across the label
PX_PER_MM = DPI / 25.4

# The label's RFID tag only carries a barcode, not its dimensions. Sizes are
# resolved in this order: KNOWN_LABELS (manual overrides, barcode ->
# (length_mm, width_mm)), the local cache, the Niimbot cloud (sends only the
# roll barcode to print.niimbot.com), then DEFAULT_LABEL_MM.
KNOWN_LABELS: dict[str, tuple[float, float]] = {}
DEFAULT_LABEL_MM = (40, 12)
MODEL_NAME = "D11_H"
CLOUD_URL = "https://print.niimbot.com/api/template/getCloudTemplateByOneCode"
CACHE_FILE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "niimbot" / "labels.json"
AUTO = "auto"                  # size_mm value meaning "detect from loaded roll"


class Cmd(IntEnum):
    PRINT_START = 0x01
    PAGE_START = 0x03
    SET_PAGE_SIZE = 0x13
    SET_QUANTITY = 0x15
    GET_RFID = 0x1A
    SET_DENSITY = 0x21
    SET_LABEL_TYPE = 0x23
    GET_INFO = 0x40
    EMPTY_ROW = 0x84
    BITMAP_ROW = 0x85
    PRINT_STATUS = 0xA3
    CONNECT = 0xC1
    HEARTBEAT = 0xDC
    PAGE_END = 0xE3
    PRINT_END = 0xF3


class InfoKey(IntEnum):
    DENSITY = 1
    PRINT_SPEED = 2
    LABEL_TYPE = 3
    LANGUAGE = 6
    AUTO_SHUTDOWN = 7
    DEVICE_TYPE = 8
    SOFTWARE_VERSION = 9
    BATTERY = 10
    SERIAL = 11
    HARDWARE_VERSION = 12


class LabelType(IntEnum):
    GAP = 1
    BLACK_MARK = 2
    CONTINUOUS = 3
    PERFORATED = 4
    TRANSPARENT = 5


# Responses whose code isn't simply request+1
_RESPONSE_CODE = {Cmd.GET_RFID: 0x1B, Cmd.PRINT_STATUS: 0xB3, Cmd.CONNECT: 0xC2,
                  Cmd.HEARTBEAT: 0xDD, Cmd.SET_DENSITY: 0x31, Cmd.SET_LABEL_TYPE: 0x33}
_ERR_CODES = {0x00: "command not supported", 0xDB: "printer reported error"}


class PrinterError(RuntimeError):
    pass


# --------------------------------------------------------------------------- packets

def encode_packet(cmd: int, data: bytes = b"") -> bytes:
    checksum = cmd ^ len(data)
    for b in data:
        checksum ^= b
    return bytes((0x55, 0x55, cmd, len(data))) + data + bytes((checksum, 0xAA, 0xAA))


@dataclass
class Packet:
    cmd: int
    data: bytes


class _PacketReader:
    """Reassembles packets from BLE notification chunks."""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, chunk: bytes) -> Iterator[Packet]:
        self.buf += chunk
        while True:
            start = self.buf.find(b"\x55\x55")
            if start < 0:
                self.buf.clear()
                return
            del self.buf[:start]
            if len(self.buf) < 4:
                return
            n = self.buf[3]
            total = 4 + n + 3
            if len(self.buf) < total:
                return
            raw = bytes(self.buf[:total])
            del self.buf[:total]
            if raw[-2:] != b"\xaa\xaa":
                continue
            yield Packet(raw[2], raw[4:4 + n])


# --------------------------------------------------------------------------- data

@dataclass
class RfidInfo:
    uuid: str
    barcode: str
    serial: str
    total: int
    used: int
    label_type: int

    @property
    def remaining(self) -> int:
        return self.total - self.used


@dataclass
class LabelSpec:
    barcode: str
    length_mm: float
    width_mm: float
    name: str = ""
    printable_mm: tuple[float, float, float, float] | None = None   # x, y, w, h
    printers: list[str] = field(default_factory=list)
    source: str = "cloud"           # "manual" | "cache" | "cloud"

    @property
    def size_mm(self) -> tuple[float, float]:
        return (self.length_mm, self.width_mm)

    @property
    def compatible(self) -> bool:
        return not self.printers or MODEL_NAME in self.printers


def _spec_from_cloud(barcode: str, d: dict) -> LabelSpec:
    names = {n.get("languageCode"): n.get("name") for n in d.get("names") or []}
    region = next((r for r in d.get("editableRegion") or [] if r.get("isMain")), None)
    printers = [m.strip() for m in ((d.get("profile") or {}).get("machineName") or "").split(",")
                if m.strip()]
    return LabelSpec(
        barcode=barcode,
        length_mm=float(d["width"]),
        width_mm=float(d["height"]),
        name=names.get("en") or d.get("name", ""),
        printable_mm=(region["x"], region["y"], region["width"], region["height"]) if region else None,
        printers=printers,
    )


def _load_cache() -> dict:
    try:
        return json.loads(CACHE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _save_cache(cache: dict):
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(cache, indent=1, ensure_ascii=False))
    except OSError:
        pass


def lookup_label(barcode: str, *, cloud: bool = True, timeout: float = 5.0) -> LabelSpec | None:
    """Resolve a roll barcode to its LabelSpec (overrides -> cache -> Niimbot cloud).

    Returns None if unknown or the cloud is unreachable. Cloud results are cached
    in CACHE_FILE so each barcode is only fetched once.
    """
    if barcode in KNOWN_LABELS:
        length, width = KNOWN_LABELS[barcode]
        return LabelSpec(barcode, length, width, source="manual")
    cache = _load_cache()
    if barcode in cache:
        spec = LabelSpec(**{**cache[barcode], "source": "cache"})
        spec.printable_mm = tuple(spec.printable_mm) if spec.printable_mm else None
        return spec
    if not cloud:
        return None
    req = urllib.request.Request(
        CLOUD_URL, data=json.dumps({"oneCode": barcode}).encode(), method="POST",
        headers={"Content-Type": "application/json", "niimbot-user-agent": "AppVersionName/999.0.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.load(resp)
        data = body.get("data")
        if body.get("code") != 1 or not data or not data.get("width") or not data.get("height"):
            return None
        spec = _spec_from_cloud(barcode, data)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    cache[barcode] = {k: v for k, v in spec.__dict__.items() if k != "source"}
    _save_cache(cache)
    return spec


@dataclass
class PrinterInfo:
    serial: str
    software_version: str
    hardware_version: str
    battery: int                 # 0..4
    density: int
    label_type: int
    device_type: int
    rfid: RfidInfo | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class PrintStatus:
    page: int
    progress1: int
    progress2: int


# --------------------------------------------------------------------------- images

def mm_to_px(mm: float) -> int:
    return round(mm * PX_PER_MM)


def label_canvas(size_mm: tuple[float, float] = (40, 12)) -> Image.Image:
    """White 1-bit canvas matching a label (length_mm x width_mm), landscape."""
    return Image.new("1", (mm_to_px(size_mm[0]), mm_to_px(size_mm[1])), 1)


def _find_font(bold: bool = True) -> str | None:
    import subprocess
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold" if bold else "sans"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"):
        if Path(p).exists():
            return p
    return None


def render_text(text: str, size_mm: tuple[float, float] = (40, 12), *,
                font: str | None = None, font_size: int | None = None,
                margin_mm: float = 1.0, align: str = "center") -> Image.Image:
    """Render (multi-line) text onto a label canvas, auto-fitting the font size."""
    img = label_canvas(size_mm)
    draw = ImageDraw.Draw(img)
    font_path = font or _find_font()
    margin = mm_to_px(margin_mm)
    max_w, max_h = img.width - 2 * margin, img.height - 2 * margin

    def load(sz):
        return ImageFont.truetype(font_path, sz) if font_path else ImageFont.load_default(sz)

    if font_size is None:
        lo, hi = 6, max_h * 2
        while lo < hi:                         # largest size that fits
            mid = (lo + hi + 1) // 2
            l, t, r, b = draw.multiline_textbbox((0, 0), text, font=load(mid), align=align)
            if r - l <= max_w and b - t <= max_h:
                lo = mid
            else:
                hi = mid - 1
        font_size = lo
    f = load(font_size)
    l, t, r, b = draw.multiline_textbbox((0, 0), text, font=f, align=align)
    x = (img.width - (r - l)) // 2 - l
    y = (img.height - (b - t)) // 2 - t
    draw.multiline_text((x, y), text, font=f, fill=0, align=align)
    return img


def prepare_image(image: Image.Image | str | Path, size_mm: tuple[float, float] | None = (40, 12),
                  *, margin_mm: float = 1.0, dither: bool = True,
                  threshold: int = 128) -> Image.Image:
    """Load/convert an image to 1-bit landscape label art (black = printed)."""
    if not isinstance(image, Image.Image):
        image = Image.open(image)
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        bg = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(bg, image)
    image = image.convert("L")
    if size_mm:
        canvas = Image.new("L", (mm_to_px(size_mm[0]), mm_to_px(size_mm[1])), 255)
        m = 2 * mm_to_px(margin_mm)
        image = ImageOps.contain(image, (canvas.width - m, canvas.height - m), Image.LANCZOS)
        canvas.paste(image, ((canvas.width - image.width) // 2, (canvas.height - image.height) // 2))
        image = canvas
    if dither:
        return image.convert("1")
    return image.point(lambda v: 255 if v >= threshold else 0).convert("1")


# --------------------------------------------------------------------------- printer

NIIMBOT_NAME_RE = r"^(D11|D110|D101|D41|D61|B1|B18|B21|B203|B3S|H1|K3|M2|A8|Fust)[-_ ]"


def _is_printer_ble(name: str, uuids: list[str], props: dict, name_re: str = NIIMBOT_NAME_RE) -> bool:
    """True for a Niimbot printer's BLE side.

    Printers often advertise without their service UUID, and also show up as a
    classic-Bluetooth twin with the same name; that twin has a Class of Device
    and the Serial Port UUID, which BLE entries never have.
    """
    uuids = [u.lower() for u in uuids]
    if SERVICE_UUID in uuids:
        return True
    if not re.match(name_re, name or ""):
        return False
    return "Class" not in props and not any(u.startswith("00001101-") for u in uuids)


def _props(d: BLEDevice) -> dict:
    return (d.details or {}).get("props", {}) if isinstance(d.details, dict) else {}


def scan(timeout: float = 5.0) -> list[dict]:
    """Find advertising Niimbot printers: [{address, name, rssi}], strongest first.

    A printer that is already connected doesn't advertise and won't be listed.
    """
    async def _scan():
        found = await BleakScanner.discover(timeout=timeout, return_adv=True)
        return [{"address": d.address, "name": adv.local_name or d.name or d.address, "rssi": adv.rssi}
                for d, adv in found.values()
                if _is_printer_ble(adv.local_name or d.name or "", adv.service_uuids, _props(d))]
    result: list[dict] = []
    # run in a fresh thread so it works even if the caller has a running event loop
    t = threading.Thread(target=lambda: result.extend(asyncio.run(_scan())))
    t.start(); t.join()
    return sorted(result, key=lambda r: -(r["rssi"] or -999))


class Printer:
    """Niimbot D11_H over BLE. Use as a context manager or call connect()/close()."""

    def __init__(self, address: str | None = None, *, name_prefix: str = NAME_PREFIX,
                 timeout: float = 20.0, rotate: int = 90, cloud_lookup: bool = True):
        self.address = address
        self.cloud_lookup = cloud_lookup
        self.name_prefix = name_prefix
        self.timeout = timeout
        self.rotate = rotate            # degrees CCW applied to landscape art before sending
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._client: BleakClient | None = None
        self._reader = _PacketReader()
        self._queue: asyncio.Queue[Packet] | None = None
        self._lock = threading.Lock()
        # Callbacks receiving every incoming Packet (incl. unsolicited ones).
        # Called on the BLE thread; keep them quick.
        self.listeners: list = []

    # -- plumbing ----------------------------------------------------------------
    def _run(self, coro, timeout: float | None = None):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def __enter__(self) -> "Printer":
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()

    @property
    def connected(self) -> bool:
        return bool(self._client and self._client.is_connected)

    def connect(self) -> "Printer":
        self._run(self._connect())
        return self

    def close(self):
        if self._client:
            try:
                self._run(self._client.disconnect(), timeout=10)
            except Exception:
                pass
            self._client = None
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)

    async def _find_device(self) -> BLEDevice:
        name_re = "^" + re.escape(self.name_prefix)

        def match(d, adv):
            if self.address:
                return d.address.upper() == self.address.upper()
            return _is_printer_ble(adv.local_name or d.name or "", adv.service_uuids, _props(d), name_re)

        dev = await BleakScanner.find_device_by_filter(match, timeout=8)
        if dev:
            return dev
        # Already-connected devices don't advertise; look them up in BlueZ directly.
        dev = await self._bluez_known_device()
        if dev:
            return dev
        raise PrinterError(f"printer not found ({self.address or self.name_prefix + '*'}); "
                           "is it switched on? (it powers off after being idle)")

    async def _bluez_known_device(self) -> BLEDevice | None:
        try:
            from bleak.backends.bluezdbus.manager import get_global_bluez_manager
            manager = await get_global_bluez_manager()
            for path, ifaces in manager._properties.items():   # noqa: SLF001
                props = ifaces.get("org.bluez.Device1")
                if not props:
                    continue
                addr, name = props.get("Address", ""), props.get("Name", "")
                uuids = [u.lower() for u in props.get("UUIDs", [])]
                if self.address:
                    match = addr.upper() == self.address.upper()
                else:
                    match = _is_printer_ble(name, uuids, props, "^" + re.escape(self.name_prefix))
                if match:
                    return BLEDevice(addr, name, {"path": path, "props": props})
        except Exception:
            pass
        return None

    async def _connect(self, attempts: int = 3):
        for attempt in range(attempts):
            dev = await self._find_device()
            self.address = dev.address
            self._queue = asyncio.Queue()
            self._client = BleakClient(dev, timeout=self.timeout)
            try:
                await self._client.connect()
                break
            except Exception:
                if attempt == attempts - 1:
                    raise
                await asyncio.sleep(2)
        acquire = getattr(self._client._backend, "_acquire_mtu", None)   # noqa: SLF001
        if acquire:
            try:
                await acquire()
            except Exception:
                pass
        await self._client.start_notify(CHAR_UUID, self._on_notify)
        await self._request(Cmd.CONNECT, b"\x01", prefix=b"\x03")

    def _on_notify(self, _char, data: bytearray):
        for pkt in self._reader.feed(bytes(data)):
            self._queue.put_nowait(pkt)
            for cb in list(self.listeners):
                try:
                    cb(pkt)
                except Exception:
                    pass

    async def _write(self, raw: bytes):
        mtu_payload = (self._client.mtu_size or 23) - 3
        await self._client.write_gatt_char(CHAR_UUID, raw, response=len(raw) > mtu_payload)

    async def _request(self, cmd: int, data: bytes = b"", *, expect: int | None = None,
                       prefix: bytes = b"", timeout: float = 2.0, retries: int = 2) -> Packet:
        if not self.connected:
            raise PrinterError("not connected")
        if expect is None:
            expect = _RESPONSE_CODE.get(cmd, (cmd + 1) & 0xFF)
        while not self._queue.empty():          # drop stale packets
            self._queue.get_nowait()
        for attempt in range(retries + 1):
            await self._write(prefix + encode_packet(cmd, data))
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout
            while (left := deadline - loop.time()) > 0:
                try:
                    pkt = await asyncio.wait_for(self._queue.get(), left)
                except asyncio.TimeoutError:
                    break
                if pkt.cmd == expect:
                    return pkt
                if pkt.cmd in _ERR_CODES:
                    raise PrinterError(f"{_ERR_CODES[pkt.cmd]} (cmd {cmd:#04x}, data {pkt.data.hex()})")
        raise PrinterError(f"no response to command {cmd:#04x}")

    def _call(self, cmd, data=b"", **kw) -> Packet:
        with self._lock:
            return self._run(self._request(cmd, data, **kw))

    # -- queries -----------------------------------------------------------------
    def get_info(self, key: InfoKey | int) -> bytes:
        return self._call(Cmd.GET_INFO, bytes((key,)), expect=0x40 + int(key)).data

    def _info_int(self, key) -> int:
        return int.from_bytes(self.get_info(key), "big")

    @property
    def battery(self) -> int:
        return self._info_int(InfoKey.BATTERY)

    @property
    def serial(self) -> str:
        return self.get_info(InfoKey.SERIAL).decode(errors="replace")

    def rfid(self) -> RfidInfo | None:
        d = self._call(Cmd.GET_RFID, b"\x01").data
        if not d or d[0] == 0:
            return None
        uuid, i = d[:8].hex(), 8
        n = d[i]; barcode = d[i + 1:i + 1 + n].decode(errors="replace"); i += 1 + n
        n = d[i]; serial = d[i + 1:i + 1 + n].decode(errors="replace"); i += 1 + n
        total, used, ltype = struct.unpack(">HHB", d[i:i + 5])
        return RfidInfo(uuid, barcode, serial, total, used, ltype)

    def info(self) -> PrinterInfo:
        ver = lambda b: f"{int.from_bytes(b, 'big') / 100:.2f}"  # noqa: E731
        return PrinterInfo(
            serial=self.serial,
            software_version=ver(self.get_info(InfoKey.SOFTWARE_VERSION)),
            hardware_version=ver(self.get_info(InfoKey.HARDWARE_VERSION)),
            battery=self.battery,
            density=self._info_int(InfoKey.DENSITY),
            label_type=self._info_int(InfoKey.LABEL_TYPE),
            device_type=self._info_int(InfoKey.DEVICE_TYPE),
            rfid=self.rfid(),
        )

    def label(self) -> LabelSpec | None:
        """Spec of the loaded roll (via RFID barcode + lookup_label), or None."""
        r = self.rfid()
        return lookup_label(r.barcode, cloud=self.cloud_lookup) if r else None

    def label_size(self) -> tuple[float, float] | None:
        """(length_mm, width_mm) of the loaded roll, or None if unknown."""
        spec = self.label()
        return spec.size_mm if spec else None

    def _resolve_size(self, size_mm):
        if size_mm == AUTO:
            return self.label_size() or DEFAULT_LABEL_MM
        return size_mm

    def heartbeat(self) -> bytes:
        return self._call(Cmd.HEARTBEAT, b"\x01").data

    def print_status(self) -> PrintStatus:
        d = self._call(Cmd.PRINT_STATUS, b"\x01").data
        page, p1, p2 = struct.unpack(">HBB", d[:4])
        return PrintStatus(page, p1, p2)

    # -- printing ----------------------------------------------------------------
    def print_text(self, text: str, size_mm: tuple[float, float] | str = AUTO, *,
                   font: str | None = None, font_size: int | None = None,
                   margin_mm: float = 1.0, **print_kw):
        """Render text to fit the label (auto-detected by default) and print it."""
        size_mm = self._resolve_size(size_mm)
        img = render_text(text, size_mm, font=font, font_size=font_size, margin_mm=margin_mm)
        self.print_image(img, size_mm=None, **print_kw)

    def print_image(self, image: Image.Image | str | Path,
                    size_mm: tuple[float, float] | str | None = AUTO, *,
                    margin_mm: float = 1.0, copies: int = 1, density: int = 3, label_type: LabelType | int = LabelType.GAP,
                    dither: bool = True, timeout: float = 60.0):
        """Print an image laid out landscape (label length x label width).

        size_mm: "auto" (detect loaded roll), (length_mm, width_mm) to scale the
        image to fit that label inside margin_mm, or None to send it as-is
        (pixels at 300 dpi).
        """
        if not 1 <= density <= 5:
            raise ValueError("density must be 1..5")
        img = prepare_image(image, self._resolve_size(size_mm), margin_mm=margin_mm, dither=dither)
        if self.rotate:
            img = img.rotate(self.rotate, expand=True)
        if img.width > PRINTHEAD_PX:
            raise ValueError(f"label is {img.width}px across, printhead max is {PRINTHEAD_PX}px "
                             f"({PRINTHEAD_PX / PX_PER_MM:.1f} mm)")
        with self._lock:
            self._run(self._print(img, copies, density, int(label_type)), timeout=timeout + 30)

    async def _print(self, img: Image.Image, copies: int, density: int, label_type: int):
        await self._request(Cmd.SET_DENSITY, bytes((density,)))
        await self._request(Cmd.SET_LABEL_TYPE, bytes((label_type,)))
        await self._request(Cmd.PRINT_START, struct.pack(">H4xB", copies, 0))
        try:
            await self._request(Cmd.PAGE_START, b"\x01")
            await self._request(Cmd.SET_PAGE_SIZE, struct.pack(">HHH", img.height, img.width, copies))
            for raw in self._image_packets(img):
                await self._write(raw)
                await asyncio.sleep(0.005)
            await self._wait_ok(Cmd.PAGE_END, b"\x01")
            await self._wait_printed(copies)
        finally:
            await self._wait_ok(Cmd.PRINT_END, b"\x01")

    async def _wait_ok(self, cmd, data, tries: int = 100):
        for _ in range(tries):
            if (await self._request(cmd, data)).data[:1] == b"\x01":
                return
            await asyncio.sleep(0.1)
        raise PrinterError(f"printer did not accept command {cmd:#04x}")

    async def _wait_printed(self, copies: int, timeout: float = 60.0):
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            d = (await self._request(Cmd.PRINT_STATUS, b"\x01")).data
            if struct.unpack(">H", d[:2])[0] >= copies:
                return
            await asyncio.sleep(0.2)
        raise PrinterError("timed out waiting for print to finish")

    @staticmethod
    def _image_packets(img: Image.Image) -> Iterator[bytes]:
        """Encode rows (black=1), merging identical consecutive rows."""
        inverted = ImageOps.invert(img.convert("L")).convert("1")
        row_bytes = (img.width + 7) // 8
        data = inverted.tobytes()                       # rows packed, MSB first
        stride = (inverted.width + 7) // 8
        rows = [data[y * stride:(y + 1) * stride].ljust(row_bytes, b"\0") for y in range(img.height)]
        chunk = max(1, PRINTHEAD_PX // 8 // 3)
        y = 0
        while y < len(rows):
            row, n = rows[y], 1
            while y + n < len(rows) and rows[y + n] == row and n < 255:
                n += 1
            if not any(row):
                yield encode_packet(Cmd.EMPTY_ROW, struct.pack(">HB", y, n))
            else:
                counts = [0, 0, 0]
                for i, b in enumerate(row):
                    counts[min(i // chunk, 2)] += bin(b).count("1")
                counts = [min(c, 255) for c in counts]
                yield encode_packet(Cmd.BITMAP_ROW, struct.pack(">H3BB", y, *counts, n) + row)
            y += n


# --------------------------------------------------------------------------- CLI

def _size(s: str) -> tuple[float, float] | str:
    if s == AUTO:
        return AUTO
    a, b = s.lower().split("x")
    return float(a), float(b)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Niimbot D11_H BLE label printer")
    ap.add_argument("--address", help="BLE MAC address (default: auto-detect D11_H*)")
    ap.add_argument("--offline", action="store_true", help="don't query the Niimbot cloud for label sizes")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="show printer and label info")
    for name in ("text", "image"):
        p = sub.add_parser(name)
        p.add_argument("value", help="text to print" if name == "text" else "image file")
        p.add_argument("--size", type=_size, default=AUTO, help="label LENGTHxWIDTH in mm, or 'auto' (default)")
        p.add_argument("--density", type=int, default=3, choices=range(1, 6))
        p.add_argument("--copies", type=int, default=1)
        p.add_argument("--rotate", type=int, default=90, help="rotation applied before sending (default 90)")
        p.add_argument("--preview", metavar="PNG", help="save rendered label to PNG instead of printing")
        if name == "text":
            p.add_argument("--font", help="path to a .ttf font")
            p.add_argument("--font-size", type=int)
    args = ap.parse_args(argv)

    if getattr(args, "preview", None):
        size = DEFAULT_LABEL_MM if args.size == AUTO else args.size
        img = (render_text(args.value, size, font=args.font, font_size=args.font_size)
               if args.cmd == "text" else prepare_image(args.value, size))
        img.save(args.preview)
        print(f"saved {args.preview} ({img.width}x{img.height}px)")
        return

    with Printer(args.address, rotate=getattr(args, "rotate", 90), cloud_lookup=not args.offline) as p:
        if args.cmd == "info":
            i = p.info()
            print(f"address:   {p.address}")
            print(f"serial:    {i.serial}")
            print(f"firmware:  {i.software_version}  hardware: {i.hardware_version}")
            print(f"battery:   {i.battery}/4")
            print(f"density:   {i.density}  label type: {LabelType(i.label_type).name if i.label_type in LabelType._value2member_map_ else i.label_type}")
            if i.rfid:
                r = i.rfid
                print(f"labels:    {r.remaining} left of {r.total} (barcode {r.barcode}, serial {r.serial})")
                spec = lookup_label(r.barcode, cloud=p.cloud_lookup)
                if spec:
                    print(f"label:     {spec.name or '?'}  {spec.length_mm:g}x{spec.width_mm:g} mm ({spec.source})")
                    if spec.printable_mm:
                        x, y, w, h = spec.printable_mm
                        print(f"printable: {w:g}x{h:g} mm at ({x:g}, {y:g})")
                    if not spec.compatible:
                        print(f"warning:   label not listed for {MODEL_NAME} (for: {', '.join(spec.printers)})")
                else:
                    print(f"label:     unknown barcode, using {DEFAULT_LABEL_MM[0]}x{DEFAULT_LABEL_MM[1]} mm "
                          "(add it to KNOWN_LABELS)")
            else:
                print("labels:    no RFID roll detected")
        elif args.cmd == "text":
            p.print_text(args.value, args.size, font=args.font, font_size=args.font_size,
                         density=args.density, copies=args.copies)
            print("printed")
        else:
            p.print_image(args.value, args.size, density=args.density, copies=args.copies)
            print("printed")


if __name__ == "__main__":
    main()
