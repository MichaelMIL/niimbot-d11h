"""Local web UI for the Niimbot D11_H label printer.

    .venv/bin/python webui.py            # then open http://localhost:8000
    .venv/bin/python webui.py --host 0.0.0.0   # reachable from phones on the LAN

The browser does all label rendering (WYSIWYG, any font, emoji); this server
only bridges HTTP <-> BLE via niimbot.py.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

import niimbot
from niimbot import LabelType, Printer, PrinterError, lookup_label

STATIC = Path(__file__).with_name("static")


class PrinterManager:
    """Owns at most one connected Printer and caches its state."""

    def __init__(self, cloud_lookup: bool = True):
        self.cloud_lookup = cloud_lookup
        self.printer: Printer | None = None
        self.lock = threading.RLock()
        self.info: dict | None = None
        self.label: dict | None = None
        self.last_error: str | None = None
        self.busy = False

    # -- connection --------------------------------------------------------------
    def connect(self, address: str | None):
        with self.lock:
            self.disconnect()
            p = Printer(address, cloud_lookup=self.cloud_lookup)
            try:
                p.connect()
            except Exception:
                p.close()
                raise
            self.printer = p
            self.refresh()

    def disconnect(self):
        with self.lock:
            if self.printer:
                self.printer.close()
            self.printer, self.info, self.label = None, None, None

    @property
    def connected(self) -> bool:
        return bool(self.printer and self.printer.connected)

    def _ensure(self) -> Printer:
        if self.connected:
            return self.printer
        if self.printer:                       # dropped: reconnect to same address
            addr = self.printer.address
            self.connect(addr)
            return self.printer
        raise PrinterError("no printer connected")

    # -- state -------------------------------------------------------------------
    def refresh(self, full: bool = True):
        with self.lock:
            p = self._ensure()
            if full or not self.info:
                i = p.info()
                self.info = {
                    "address": p.address, "serial": i.serial,
                    "firmware": i.software_version, "hardware": i.hardware_version,
                    "battery": i.battery, "density": i.density,
                }
                r = i.rfid
            else:
                self.info["battery"] = p.battery
                r = p.rfid()
            self.label = self._label_dict(r)

    def _label_dict(self, r) -> dict | None:
        if not r:
            return None
        d = {"barcode": r.barcode, "serial": r.serial, "total": r.total, "used": r.used,
             "remaining": r.remaining, "type": LabelType(r.label_type).name.lower()
             if r.label_type in LabelType._value2member_map_ else r.label_type}
        spec = lookup_label(r.barcode, cloud=self.cloud_lookup)
        if spec:
            d.update(name=spec.name, length_mm=spec.length_mm, width_mm=spec.width_mm,
                     printable_mm=spec.printable_mm, compatible=spec.compatible, source=spec.source)
        return d

    def status(self, poll: bool = False) -> dict:
        if poll and self.connected and not self.busy:
            try:
                self.refresh(full=False)
            except Exception as e:             # keep stale data, report error
                self.last_error = str(e)
        return {
            "connected": self.connected,
            "address": self.printer.address if self.printer else None,
            "busy": self.busy, "info": self.info, "label": self.label,
            "error": self.last_error,
            "model": {"dpi": niimbot.DPI, "printhead_px": niimbot.PRINTHEAD_PX,
                      "default_label_mm": niimbot.DEFAULT_LABEL_MM},
        }

    # -- printing ----------------------------------------------------------------
    def print_png(self, png: bytes, copies: int, density: int):
        img = Image.open(io.BytesIO(png))
        with self.lock:
            p = self._ensure()
            self.busy = True
            try:
                p.print_image(img, size_mm=None, copies=copies, density=density, dither=False)
            finally:
                self.busy = False
            try:
                self.refresh(full=False)
            except Exception:
                pass


class Handler(BaseHTTPRequestHandler):
    mgr: PrinterManager

    def log_message(self, fmt, *args):         # quieter console
        if not self.path.startswith("/api/status"):
            super().log_message(fmt, *args)

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/status":
            return self._json(self.mgr.status(poll="poll=1" in self.path))
        if path == "/api/scan":
            found = niimbot.scan(5)
            if self.mgr.connected and not any(f["address"] == self.mgr.printer.address for f in found):
                found.insert(0, {"address": self.mgr.printer.address,
                                 "name": f"connected ({self.mgr.printer.address})", "rssi": None})
            return self._json({"printers": found})
        if path == "/":
            path = "/index.html"
        f = (STATIC / path.lstrip("/")).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self._json({"error": "not found"}, 404)
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript",
                 ".css": "text/css", ".svg": "image/svg+xml",
                 ".json": "application/json", ".png": "image/png"}.get(f.suffix, "application/octet-stream")
        data = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            body = self._body()
            if path == "/api/connect":
                self.mgr.connect(body.get("address") or None)
            elif path == "/api/disconnect":
                self.mgr.disconnect()
            elif path == "/api/refresh":
                self.mgr.refresh(full=True)
            elif path == "/api/print":
                png = base64.b64decode(body["png"].split(",", 1)[-1])
                self.mgr.print_png(png, int(body.get("copies", 1)), int(body.get("density", 3)))
            else:
                return self._json({"error": "not found"}, 404)
            self.mgr.last_error = None
            return self._json({"ok": True, **self.mgr.status()})
        except Exception as e:
            traceback.print_exc()
            self.mgr.last_error = str(e) or type(e).__name__
            return self._json({"ok": False, "error": self.mgr.last_error, **self.mgr.status()}, 500)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--offline", action="store_true", help="no Niimbot cloud label lookup")
    args = ap.parse_args()
    Handler.mgr = PrinterManager(cloud_lookup=not args.offline)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Niimbot web UI on http://{'localhost' if args.host in ('127.0.0.1', 'localhost') else args.host}:{args.port}", flush=True)
    if args.host in ("0.0.0.0", "::"):
        import socket
        try:                                   # the address other devices (phones) should use
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 1))
                print(f"  from a phone on the same network: http://{s.getsockname()[0]}:{args.port}", flush=True)
        except OSError:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        Handler.mgr.disconnect()


if __name__ == "__main__":
    main()
