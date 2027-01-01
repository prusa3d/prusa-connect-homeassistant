// Reads print files (.bgcode and .gcode) into paths with a schedule. No UI, testable on its own.

/** Unpack heatshrink (windowBits: 11 or 12 bits, len: 4 bits) */
export function heatshrink(input, resize, windowBits, len = 4) {
  const out = new Uint8Array(resize);
  let bytesIn = 0, bits = 0, i = 0, n = 0;
  const readBits = b => {
    while (bits < b) { if (i >= input.length) return -1; bytesIn = ((bytesIn << 8) | input[i++]) & 0xffffff; bits += 8; }
    bits -= b;
    return (bytesIn >> bits) & ((1 << b) - 1);
  };
  while (n < resize) {
    const kind = readBits(1);
    if (kind < 0) break;
    if (kind) { const z = readBits(8); if (z < 0) break; out[n++] = z; continue; }
    const backRef = readBits(windowBits), copyCount = readBits(len);
    if (backRef < 0 || copyCount < 0) break;
    for (let k = 0; k <= copyCount && n < resize; k++, n++) out[n] = n > backRef ? out[n - backRef - 1] : 0;
  }
  if (n < resize) throw new Error('the print file is incomplete');
  return out;
}

const PACKED_CHARS = [...'0123456789. \nGX'].map(z => z.charCodeAt(0));
/** Unpack MeatPack. Its state does not carry over: every block starts anew. */
export function meatpack(input) {
  const out = new Uint8Array(input.length * 2 + 2);
  let n = 0, packed = false, noSpaces = false, signal = 0, literals = 0, second = -1;
  const unpackChar = c => (c === 11 && noSpaces ? 69 : PACKED_CHARS[c]);
  const take = b => {
    if (!packed) { out[n++] = b; return; }
    if (literals) {
      out[n++] = b; literals--;
      if (second >= 0) { out[n++] = second; second = -1; }
      return;
    }
    const lower = b & 15, upper = b >> 4;
    if (lower === 15) { if (upper === 15) literals = 2; else { literals = 1; second = unpackChar(upper); } return; }
    out[n++] = unpackChar(lower);
    if (lower !== 12) { if (upper === 15) literals = 1; else out[n++] = unpackChar(upper); }
  };
  for (const b of input) {
    if (b === 255) { signal++; continue; }     // 0xFF twice introduces a command
    if (signal >= 2) {
      signal = 0;
      if (b === 251) packed = true; else if (b === 250 || b === 249) packed = false;
      else if (b === 247) noSpaces = true; else if (b === 246) noSpaces = false;
      continue;
    }
    if (signal) { signal = 0; take(255); }
    take(b);
  }
  return out.subarray(0, n);
}

async function deflate(payload) {
  return new Uint8Array(await new Response(new Blob([payload]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());
}

/** The file's text, piece by piece: { text, header: true for the slicer's metadata } */
export async function* textPieces(bytesIn) {
  const bytes = new Uint8Array(bytesIn), dataView = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength), text = new TextDecoder();
  if (text.decode(bytes.subarray(0, 4)) !== 'GCDE') {
    for (let i = 0; i < bytes.length; i += 262144) yield { text: text.decode(bytes.subarray(i, i + 262144), { stream: true }) };
    return;
  }
  const checksum = dataView.getUint16(8, true) ? 4 : 0;
  for (let p = 10; p + 8 <= bytes.length;) {
    const blockType = dataView.getUint16(p, true), kind = dataView.getUint16(p + 2, true), raw = dataView.getUint32(p + 4, true);
    let len = raw; p += 8;
    if (kind) { len = dataView.getUint32(p, true); p += 4; }
    const encoding = dataView.getUint16(p, true); p += blockType === 5 ? 6 : 2;
    if (p + len > bytes.length) throw new Error('the print file is incomplete');
    if (blockType === 1 || blockType === 2) {
      let d = bytes.subarray(p, p + len);
      if (kind === 1) d = await deflate(d); else if (kind === 2 || kind === 3) d = heatshrink(d, raw, kind === 2 ? 11 : 12);
      if (blockType === 1 && encoding) d = meatpack(d);
      yield { text: text.decode(d, { stream: blockType === 1 }), header: blockType === 2 };
    }
    p += len + checksum;
  }
}

class GrowingArray {   // a growing array of numbers
  constructor(ArrayType, n = 65536) { this.d = new ArrayType(n); this.n = 0; }
  push(v) { if (this.n === this.d.length) { const d = new this.d.constructor(this.n * 2); d.set(this.d); this.d = d; } this.d[this.n++] = v; }
  finished() { return this.d.slice(0, this.n); }
}

const OUTER = /external|outer|overhang|top|skirt|brim|wipe tower|prime tower|support|ironing|^skin$|bridge/i;
export const KIND = { TRAVEL: 0, INNER: 1, OUTER: 2 };

/**
 * Returns { x, y, z, t (seconds), kind, tool, beadHeight, beadWidth, layerNo, layerList: [{ z, from }], percent: [time of each percent], totalTime, colors }
 * Point i is the end of move i, its start is point i-1.
 */
export async function readPrint(bytesIn, { pause = () => new Promise(r => setTimeout(r)), aborted = () => false } = {}) {
  const F = Float32Array, U = Uint8Array;
  const f = { x: new GrowingArray(F), y: new GrowingArray(F), z: new GrowingArray(F), t: new GrowingArray(F), kind: new GrowingArray(U), tool: new GrowingArray(U), beadHeight: new GrowingArray(F), beadWidth: new GrowingArray(F), layerNo: new GrowingArray(Uint16Array) };
  let x = 0, y = 0, z = 0, e = 0, v = 50, elapsed = 0, tool = 0, relXYZ = false, relE = false, kind = KIND.OUTER, hasTypes = false, own = false;
  let beadHeight = .2, beadWidth = .45, layerHeight = 0, layerZ = -1, leftover = '', colors = [], remainingMinutes = null, sawEnd = false;
  const layerList = [], marks = [];
  const addPoint = (nx, ny, nz, dE, dt) => {
    const printing = dE > 0 && (nx !== x || ny !== y);
    if (printing && !own && (nz - layerZ > .04 || nz < layerZ - 1)) {
      // A new layer begins once material is really laid down. Much lower means the next object starts.
      { beadHeight = layerHeight || (layerZ < 0 || nz < layerZ ? nz : nz - layerZ); layerZ = nz; layerList.push({ z: nz, from: f.x.n }); }
    }
    elapsed += dt; x = nx; y = ny; z = nz;
    f.x.push(x); f.y.push(y); f.z.push(z); f.t.push(elapsed); f.tool.push(tool); f.beadHeight.push(beadHeight); f.beadWidth.push(beadWidth);
    f.kind.push(printing && !own ? kind : KIND.TRAVEL); f.layerNo.push(Math.max(0, layerList.length - 1));
  };
  addPoint(0, 0, 0, 0, 0);

  const parseLine = s => {
    if (!s) return;
    const c0 = s.charCodeAt(0);
    if (c0 === 59) {            // comment
      if (s.startsWith(';TYPE:')) { const n = s.slice(6).trim(); hasTypes = true; own = n === 'Custom'; kind = OUTER.test(n) ? KIND.OUTER : KIND.INNER; }
      else if (s.startsWith(';HEIGHT:')) { layerHeight = Number(s.slice(8)) || layerHeight; beadHeight = layerHeight; }
      else if (s.startsWith(';WIDTH:')) beadWidth = Number(s.slice(7)) || beadWidth;
      else if (/^; ?(extruder|filament)_colour/.test(s)) metadataLine(s.slice(1));
      return;
    }
    if (c0 === 84) { const n = Number(s.slice(1).split(/[^0-9]/)[0]); if (s[1] >= '0' && s[1] <= '9') tool = n; return; }
    if (c0 !== 71 && c0 !== 77) return;
    let i = 1; const lineEnd = (j => (j < 0 ? s.length : j))(s.indexOf(';'));
    while (i < lineEnd && s.charCodeAt(i) >= 48 && s.charCodeAt(i) <= 57) i++;
    const nr = Number(s.slice(1, i));
    if (c0 === 77) {
      if (nr === 82) relE = false; else if (nr === 83) relE = true;
      else if (nr === 73) {
        const p = s.match(/P(\d+)/), r = s.match(/R(\d+)/);
        if (p) { if (!sawEnd) marks.push({ p: Number(p[1]), i: f.x.n - 1 }); sawEnd ||= Number(p[1]) >= 100; if (r) remainingMinutes ??= Number(r[1]); }
      }
      return;
    }
    if (nr === 90) { relXYZ = false; relE = false; return; }
    if (nr === 91) { relXYZ = true; relE = true; return; }
    if (nr > 3 && nr !== 92) return;
    let X, Y, Z, E, I = 0, J = 0;
    while (i < lineEnd) {
      const b = s.charCodeAt(i++) & 0xdf;
      if (b < 65 || b > 90) continue;
      let a = i; while (a < lineEnd && s.charCodeAt(a) === 32) a++;
      let k = a; while (k < lineEnd) { const q = s.charCodeAt(k); if ((q >= 48 && q <= 57) || q === 46 || q === 45 || q === 43) k++; else break; }
      const w = k > a ? Number(s.slice(a, k)) : NaN; i = k;
      if (Number.isNaN(w)) continue;
      if (b === 88) X = w; else if (b === 89) Y = w; else if (b === 90) Z = w; else if (b === 69) E = w; else if (b === 70) v = w / 60 || v; else if (b === 73) I = w; else if (b === 74) J = w;
    }
    if (nr === 92) { if (E !== undefined) e = E; return; }
    const o = relXYZ ? [x, y, z] : [0, 0, 0];
    const nx = X === undefined ? x : o[0] + X, ny = Y === undefined ? y : o[1] + Y, nz = Z === undefined ? z : o[2] + Z;
    const dE = E === undefined ? 0 : relE ? E : E - e;
    if (E !== undefined) e = relE ? e + E : E;
    if (nr < 2) {
      const w = Math.hypot(nx - x, ny - y, nz - z);
      if (w) addPoint(nx, ny, nz, dE, w / v + .01); else elapsed += Math.abs(dE) / v;
      return;
    }
    // Arc: split into pieces of at most 1 mm or 10 degrees
    const mx = x + I, my = y + J, r = Math.hypot(I, J), a0 = Math.atan2(y - my, x - mx), z0 = z;
    let w = Math.atan2(ny - my, nx - mx) - a0;
    if (nr === 2 && w >= -1e-6) w -= 2 * Math.PI; if (nr === 3 && w <= 1e-6) w += 2 * Math.PI;
    const n = Math.max(1, Math.min(120, Math.ceil(Math.min(Math.abs(w) * r, Math.abs(w) / .17)))), dt = Math.hypot(Math.abs(w) * r, nz - z) / v / n;
    for (let k = 1; k <= n; k++) {
      const q = a0 + w * k / n;
      addPoint(k === n ? nx : mx + r * Math.cos(q), k === n ? ny : my + r * Math.sin(q), z0 + (nz - z0) * k / n, dE / n, dt);
    }
  };
  const metadataLine = s => {
    const m = s.match(/^\s*(extruder|filament)_colour\s*=\s*(.*)/);
    if (!m) return;
    const l = m[2].split(';').map(c => (/^"?#[0-9a-f]{6}/i.test(c.trim()) ? c.trim().replace(/"/g, '').slice(0, 7) : ''));
    // The filament's color wins, an extruder's own color wins over that
    colors = m[1] === 'extruder' ? l.map((c, i) => c || colors[i] || '') : l.map((c, i) => (extruder[i] || c));
    if (m[1] === 'extruder') extruder = l;
  };
  let extruder = [], clock = performance.now();

  for await (const piece of textPieces(bytesIn)) {
    if (aborted()) return null;
    if (piece.header) { piece.text.split('\n').forEach(metadataLine); continue; }
    const lines = (leftover + piece.text).split('\n'); leftover = lines.pop();
    for (const s of lines) parseLine(s);
    if (performance.now() - clock > 12) { await pause(); clock = performance.now(); }
  }
  parseLine(leftover);
  const d = Object.fromEntries(Object.entries(f).map(([k, l]) => [k, l.finished()]));
  if (!layerList.length) throw new Error('the print file holds no paths');
  if (!hasTypes) for (let i = 0; i < d.kind.length; i++) if (d.kind[i]) d.kind[i] = KIND.OUTER;

  // Schedule: between two percentages of the slicer the own rough estimate is stretched
  const raw = d.t.slice(), lastIndex = raw.length - 1, totalTime = remainingMinutes ? remainingMinutes * 60 : raw[lastIndex] * 1.3;
  const anchors = [{ p: 0, i: 0 }];
  for (const m of marks) if (m.p > anchors.at(-1).p && m.p <= 100 && m.i > anchors.at(-1).i) anchors.push(m);
  if (anchors.at(-1).p < 100) anchors.push({ p: 100, i: lastIndex });
  const percent = new Float32Array(102).fill(totalTime);
  for (let k = 1; k < anchors.length; k++) {
    const a = anchors[k - 1], b = anchors[k], rawSpan = raw[b.i] - raw[a.i] || 1;
    if (marks.length < 5) { const g = totalTime / (raw[lastIndex] || 1); for (let i = a.i + 1; i <= b.i; i++) d.t[i] = raw[i] * g; continue; }
    for (let i = a.i + 1; i <= b.i; i++) d.t[i] = (a.p + (b.p - a.p) * (raw[i] - raw[a.i]) / rawSpan) * totalTime / 100;
  }
  for (let i = anchors.at(-1).i + 1; i <= lastIndex; i++) d.t[i] = totalTime;
  for (let p = 0; p <= 100; p++) percent[p] = p * totalTime / 100;
  return { ...d, layerList, percent, totalTime, colors };
}

/** Index of the move that runs at time t */
export function moveIndex(t, times) {
  let a = 1, b = times.length - 1;
  while (a < b) { const m = (a + b) >> 1; if (times[m] < t) a = m + 1; else b = m; }
  return a;
}

/**
 * Where the printer is, in seconds of the schedule. Printers report only whole percents, and Z when the layer changes.
 * percent, percentSince: progress and when it last changed (ms), zmm, zSince: the same for Z
 */
export function scheduleTime(printData, { percent, percentSince, zmm, zSince }, now, speedFactor = 1) {
  const p = Math.max(0, Math.min(100, Math.floor(percent || 0)));
  const s = printData.layerList;
  // Z stands still between two layer changes of a print. Short hops while lifting do not count.
  const accept = zmm !== null && zmm !== undefined && now - zSince >= 3000;
  // Objects printed one after another reach a height several times. The layer that fits the progress counts.
  const fitsProgress = i => printData.t[s[i].from - 1] <= printData.percent[p + 1] + printData.totalTime * .02 && (s[i + 1] ? printData.t[s[i + 1].from - 1] : printData.totalTime) >= printData.percent[p] - printData.totalTime * .02;
  const k = accept ? s.findIndex((q, i) => Math.abs(q.z - zmm) < .03 && fitsProgress(i)) : -1;
  if (p === 0 && k < 0) return 0;
  const lower = printData.percent[p], upper = printData.percent[p + 1] + printData.totalTime * .002;
  let t = lower + Math.max(0, now - percentSince) / 1000 * speedFactor;
  if (k >= 0) {
    const from = printData.t[Math.max(0, s[k].from - 1)], until = s[k + 1] ? printData.t[s[k + 1].from - 1] : printData.totalTime;
    // The more recent reading leads, the other one limits it
    if (zSince > percentSince || p === 0) t = from + (now - zSince) / 1000 * speedFactor;
    return Math.min(Math.max(t, from), until, Math.max(upper, from));
  }
  return Math.min(t, upper, printData.totalTime);
}
