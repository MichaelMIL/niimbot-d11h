// Niimbot D11_H driver for Web Bluetooth: the browser talks to the printer
// directly, no server needed. Same protocol as niimbot.py (see docs/protocol.md).
// Works in Chrome / Edge / Opera on Android, Windows, macOS, Linux and ChromeOS,
// and in Bluefy on iOS. Needs a secure context (https:// or localhost).
"use strict";

const NIIMBOT = (() => {
  const SERVICE = "e7810a71-73ae-499d-8c15-faa9aef0c3f2";
  const CHAR = "bef8d6c9-9c21-4c9e-b632-bd58c1009f9f";
  const PRINTHEAD_PX = 178;
  const NAME_PREFIXES = ["D11", "D110", "D101", "D41", "D61", "B1", "B18", "B21", "B203", "B3S", "H1", "K3", "M2", "A8", "Fust"];
  const CLOUD_URL = "https://print.niimbot.com/api/template/getCloudTemplateByOneCode";
  const CMD = { PRINT_START: 0x01, PAGE_START: 0x03, SET_PAGE_SIZE: 0x13, GET_RFID: 0x1A, SET_DENSITY: 0x21,
    SET_LABEL_TYPE: 0x23, GET_INFO: 0x40, EMPTY_ROW: 0x84, BITMAP_ROW: 0x85, PRINT_STATUS: 0xA3, CONNECT: 0xC1,
    HEARTBEAT: 0xDC, PAGE_END: 0xE3, PRINT_END: 0xF3 };
  const INFO = { DENSITY: 1, LABEL_TYPE: 3, DEVICE_TYPE: 8, SOFTWARE_VERSION: 9, BATTERY: 10, SERIAL: 11, HARDWARE_VERSION: 12 };
  const LABEL_TYPES = { 1: "gap", 2: "black_mark", 3: "continuous", 4: "perforated", 5: "transparent" };
  // responses whose code isn't request + 1
  const RESPONSE = { 0x1A: 0x1B, 0xA3: 0xB3, 0xC1: 0xC2, 0xDC: 0xDD, 0x21: 0x31, 0x23: 0x33 };
  const ERRORS = { 0x00: "command not supported", 0xDB: "printer reported error" };
  // Roll specs seen before, so a roll is recognised even when the cloud is unreachable.
  const KNOWN_LABELS = {
    "01222281": { name: "T12*40-155WHITE", length_mm: 40, width_mm: 12, printable_mm: [1, 0.3, 38.7, 11.4], printers: ["D11", "D11_H", "D110", "D101"] },
  };

  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const hex = n => "0x" + n.toString(16).padStart(2, "0");

  function packet(cmd, data = []) {
    let x = cmd ^ data.length;
    for (const b of data) x ^= b;
    return Uint8Array.from([0x55, 0x55, cmd, data.length, ...data, x, 0xAA, 0xAA]);
  }

  class Reader {                     // reassembles packets from notification chunks
    constructor() { this.buf = []; }
    *feed(bytes) {
      this.buf.push(...bytes);
      for (;;) {
        let s = 0;
        while (s + 1 < this.buf.length && !(this.buf[s] === 0x55 && this.buf[s + 1] === 0x55)) s++;
        if (s + 1 >= this.buf.length) { this.buf = this.buf.slice(s); return; }
        this.buf = this.buf.slice(s);
        if (this.buf.length < 4) return;
        const total = 4 + this.buf[3] + 3;
        if (this.buf.length < total) return;
        const raw = this.buf.slice(0, total);
        this.buf = this.buf.slice(total);
        if (raw[total - 2] === 0xAA && raw[total - 1] === 0xAA) yield { cmd: raw[2], data: Uint8Array.from(raw.slice(4, 4 + raw[3])) };
      }
    }
  }

  const be = d => d.reduce((a, b) => a * 256 + b, 0);
  const text = d => new TextDecoder().decode(d);

  function parseRfid(d) {
    if (!d.length || d[0] === 0) return null;
    let i = 8;
    const uuid = [...d.slice(0, 8)].map(b => b.toString(16).padStart(2, "0")).join("");
    let n = d[i]; const barcode = text(d.slice(i + 1, i + 1 + n)); i += 1 + n;
    n = d[i]; const serial = text(d.slice(i + 1, i + 1 + n)); i += 1 + n;
    const total = d[i] * 256 + d[i + 1], used = d[i + 2] * 256 + d[i + 3], type = d[i + 4];
    return { uuid, barcode, serial, total, used, remaining: total - used, type: LABEL_TYPES[type] || type };
  }

  // ------------------------------------------------------------------ label lookup
  const CACHE_KEY = "niimbot.labelCache";
  function cache() { try { return JSON.parse(localStorage.getItem(CACHE_KEY)) || {}; } catch { return {}; } }
  async function lookupLabel(barcode, { cloud = true } = {}) {
    const c = cache();
    if (c[barcode]) return { ...c[barcode], source: "cache" };
    if (cloud) {
      try {
        const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 6000);
        const r = await fetch(CLOUD_URL, {
          method: "POST", signal: ctl.signal,
          headers: { "Content-Type": "application/json", "niimbot-user-agent": "AppVersionName/999.0.0" },
          body: JSON.stringify({ oneCode: barcode }),
        });
        clearTimeout(t);
        const j = await r.json(), d = j.data;
        if (j.code === 1 && d && d.width && d.height) {
          const names = Object.fromEntries((d.names || []).map(n => [n.languageCode, n.name]));
          const region = (d.editableRegion || []).find(r => r.isMain);
          const spec = {
            name: names.en || d.name || "", length_mm: +d.width, width_mm: +d.height,
            printable_mm: region ? [region.x, region.y, region.width, region.height] : null,
            printers: ((d.profile || {}).machineName || "").split(",").map(s => s.trim()).filter(Boolean),
          };
          c[barcode] = spec;
          try { localStorage.setItem(CACHE_KEY, JSON.stringify(c)); } catch { /* storage unavailable */ }
          return { ...spec, source: "cloud" };
        }
      } catch { /* offline or blocked: fall through */ }
    }
    if (KNOWN_LABELS[barcode]) return { ...KNOWN_LABELS[barcode], source: "built-in" };
    return null;
  }

  // ------------------------------------------------------------------ bitmap encoding
  // mask: Uint8Array W*H, 1 = black, landscape (label length x width).
  // The printer feeds the label lengthwise, so rotate 90° CCW: rows run along the label.
  function* imagePackets(mask, W, H) {
    const cols = H, rows = W, rowBytes = Math.ceil(cols / 8), chunk = Math.max(1, Math.floor(PRINTHEAD_PX / 8 / 3));
    const lines = [];
    for (let y = 0; y < rows; y++) {
      const row = new Uint8Array(rowBytes), sx = W - 1 - y;
      for (let x = 0; x < cols; x++) if (mask[x * W + sx]) row[x >> 3] |= 0x80 >> (x & 7);
      lines.push(row);
    }
    const same = (a, b) => a.every((v, i) => v === b[i]);
    const pop = b => { let c = 0; while (b) { c += b & 1; b >>= 1; } return c; };
    for (let y = 0; y < rows;) {
      const row = lines[y]; let n = 1;
      while (y + n < rows && n < 255 && same(lines[y + n], row)) n++;
      if (row.every(v => v === 0)) yield packet(CMD.EMPTY_ROW, [y >> 8, y & 255, n]);
      else {
        const counts = [0, 0, 0];
        row.forEach((b, i) => { counts[Math.min(Math.floor(i / chunk), 2)] += pop(b); });
        yield packet(CMD.BITMAP_ROW, [y >> 8, y & 255, ...counts.map(c => Math.min(c, 255)), n, ...row]);
      }
      y += n;
    }
  }

  // ------------------------------------------------------------------ printer
  class Printer {
    static supported() { return !!(navigator.bluetooth && window.isSecureContext); }

    constructor() {
      this.device = null; this.char = null; this.reader = new Reader();
      this.waiters = []; this.chain = Promise.resolve();
      this.withoutResponse = true;
      // Pause between row packets. Writes without response return immediately (Android
      // especially), and the printer silently drops rows it gets too fast: the label then
      // prints only its first part (the right-hand end). niimbot.py effectively spends
      // ~10 ms per row. Override with ?delay=<ms> in the page URL.
      this.packetDelay = 10;
      this.ondisconnect = null;
      this._listened = new WeakSet();
      this._onValue = ev => {
        const v = ev.target.value;
        for (const p of this.reader.feed(new Uint8Array(v.buffer, v.byteOffset, v.byteLength))) this._onPacket(p);
      };
    }

    get connected() { return !!(this.device && this.device.gatt.connected && this.char); }
    get name() { return this.device ? this.device.name : null; }
    // The page renders at 300 dpi / 178 dots (D11_H). Other Niimbot models differ (often 203 dpi).
    get tested() { return /^D11_H/i.test(this.name || ""); }

    // must be called from a user gesture (click) the first time: opens the browser's device picker
    async connect({ pick = !this.device } = {}) {
      if (pick) {
        this.device = await navigator.bluetooth.requestDevice({
          filters: [{ services: [SERVICE] }, ...NAME_PREFIXES.map(namePrefix => ({ namePrefix }))],
          optionalServices: [SERVICE],
        });
        this._listen(this.device);
      }
      let lastErr;
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          const server = await this.device.gatt.connect();
          const service = await server.getPrimaryService(SERVICE);
          // Same characteristic on every Niimbot model seen so far; fall back to any notify+write one.
          this.char = await service.getCharacteristic(CHAR).catch(async () =>
            (await service.getCharacteristics()).find(c => c.properties.notify && (c.properties.writeWithoutResponse || c.properties.write)));
          if (!this.char) throw new Error("printer has no usable characteristic");
          break;
        } catch (e) { lastErr = e; await sleep(1500); }
      }
      if (!this.char) throw lastErr || new Error("could not connect");
      this.reader = new Reader();
      this.char.removeEventListener("characteristicvaluechanged", this._onValue);
      this.char.addEventListener("characteristicvaluechanged", this._onValue);
      await this.char.startNotifications();
      await this.request(CMD.CONNECT, [1], { prefix: [0x03] });
    }

    _listen(d) {
      if (this._listened.has(d)) return;
      this._listened.add(d);
      d.addEventListener("gattserverdisconnected", () => { this.char = null; this.ondisconnect && this.ondisconnect(); });
    }

    // A printer chosen on an earlier visit, if the browser remembers it (navigator.bluetooth.getDevices:
    // Chrome with "Web Bluetooth new permissions backend"; elsewhere this returns null).
    static async remembered(id) {
      if (!id || !navigator.bluetooth || !navigator.bluetooth.getDevices) return null;
      try { return (await navigator.bluetooth.getDevices()).find(d => d.id === id) || null; } catch { return null; }
    }

    use(device) { this.device = device; this._listen(device); }

    // Resolves true once the printer advertises (switched on, in range), false on timeout.
    // Without watchAdvertisements support it resolves true at once, so callers just try to connect.
    async waitForAdvert(timeout = 10000) {
      const d = this.device;
      if (!d || !d.watchAdvertisements) return true;
      const ctl = new AbortController();
      try {
        return await new Promise(resolve => {
          const t = setTimeout(() => resolve(false), timeout);
          d.addEventListener("advertisementreceived", () => { clearTimeout(t); resolve(true); }, { once: true });
          d.watchAdvertisements({ signal: ctl.signal }).catch(() => { clearTimeout(t); resolve(true); });
        });
      } finally { ctl.abort(); }
    }

    disconnect() {
      const d = this.device;
      this.char = null;
      if (d && d.gatt.connected) d.gatt.disconnect();
    }

    forget() { this.disconnect(); this.device = null; }

    _onPacket(p) {
      const w = this.waiters.find(w => w.expect === p.cmd) || (p.cmd in ERRORS && this.waiters[0]);
      if (!w) return;            // unsolicited packet
      this.waiters.splice(this.waiters.indexOf(w), 1);
      clearTimeout(w.timer);
      if (w.expect === p.cmd) w.resolve(p);
      else w.reject(new Error(`${ERRORS[p.cmd]} (cmd ${hex(w.cmd)})`));
    }

    async _write(bytes) {
      if (!this.char) throw new Error("not connected");
      if (this.withoutResponse && this.char.writeValueWithoutResponse) {
        try { return await this.char.writeValueWithoutResponse(bytes); }
        catch (e) { if (!/length|size|large/i.test(e.message)) throw e; this.withoutResponse = false; }
      }
      return this.char.writeValueWithResponse ? this.char.writeValueWithResponse(bytes) : this.char.writeValue(bytes);
    }

    // one BLE conversation at a time: GATT operations must not overlap
    _exclusive(fn) {
      const run = this.chain.then(fn, fn);
      this.chain = run.catch(() => {});
      return run;
    }

    async _request(cmd, data = [], { expect, prefix = [], timeout = 2000, retries = 2 } = {}) {
      if (expect === undefined) expect = RESPONSE[cmd] ?? ((cmd + 1) & 0xFF);
      for (let attempt = 0; attempt <= retries; attempt++) {
        const got = new Promise((resolve, reject) => {
          const w = { cmd, expect, resolve, reject };
          w.timer = setTimeout(() => { const i = this.waiters.indexOf(w); if (i >= 0) this.waiters.splice(i, 1); resolve(null); }, timeout);
          this.waiters.push(w);
        });
        await this._write(Uint8Array.from([...prefix, ...packet(cmd, data)]));
        const p = await got;
        if (p) return p;
        if (!this.connected) break;
      }
      throw new Error(`no response to command ${hex(cmd)}`);
    }

    request(cmd, data, opts) { return this._exclusive(() => this._request(cmd, data, opts)); }

    async infoKey(key) { return (await this.request(CMD.GET_INFO, [key], { expect: 0x40 + key })).data; }

    async info() {
      const ver = d => (be(d) / 100).toFixed(2);
      return {
        address: this.device.name, serial: text(await this.infoKey(INFO.SERIAL)),
        firmware: ver(await this.infoKey(INFO.SOFTWARE_VERSION)), hardware: ver(await this.infoKey(INFO.HARDWARE_VERSION)),
        battery: be(await this.infoKey(INFO.BATTERY)), density: be(await this.infoKey(INFO.DENSITY)),
      };
    }
    async battery() { return be(await this.infoKey(INFO.BATTERY)); }
    async rfid() { return parseRfid((await this.request(CMD.GET_RFID, [1])).data); }

    // mask: Uint8Array W*H (1 = black), landscape, at 300 dpi
    print(mask, W, H, { copies = 1, density = 3, labelType = 1, onProgress } = {}) {
      if (H > PRINTHEAD_PX) return Promise.reject(new Error(`label is ${H}px across, printhead max is ${PRINTHEAD_PX}px`));
      return this._exclusive(async () => {
        const ok = async (cmd, data) => {
          for (let i = 0; i < 100; i++) { if ((await this._request(cmd, data)).data[0] === 1) return; await sleep(100); }
          throw new Error(`printer did not accept command ${hex(cmd)}`);
        };
        await this._request(CMD.SET_DENSITY, [density]);
        await this._request(CMD.SET_LABEL_TYPE, [labelType]);
        await this._request(CMD.PRINT_START, [copies >> 8, copies & 255, 0, 0, 0, 0, 0]);
        try {
          await this._request(CMD.PAGE_START, [1]);
          await this._request(CMD.SET_PAGE_SIZE, [W >> 8, W & 255, H >> 8, H & 255, copies >> 8, copies & 255]);
          const pkts = [...imagePackets(mask, W, H)];
          for (let i = 0; i < pkts.length; i++) {
            await this._write(pkts[i]);
            await sleep(this.packetDelay);
            if (onProgress && i % 20 === 0) onProgress(i / pkts.length);
          }
          await ok(CMD.PAGE_END, [1]);
          const end = Date.now() + 60000;
          for (;;) {
            const d = (await this._request(CMD.PRINT_STATUS, [1])).data;
            if (d[0] * 256 + d[1] >= copies) break;
            if (Date.now() > end) throw new Error("timed out waiting for print to finish");
            await sleep(200);
          }
        } finally {
          await ok(CMD.PRINT_END, [1]);
        }
      });
    }
  }

  return { Printer, lookupLabel, imagePackets, packet, PRINTHEAD_PX, SERVICE, CHAR };
})();
