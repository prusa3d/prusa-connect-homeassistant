import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import { KIND, moveIndex, readPrint, scheduleTime, textPieces } from '../src/print-file.js';

const FILE = fs.readFileSync(new URL('fixtures/block.bgcode', import.meta.url));   // a block of 80 x 50 x 45 mm, sliced with PrusaSlicer
const gcode = text => readPrint(new TextEncoder().encode(text).buffer);

test('binary and plain G-code give the same paths', async () => {
  let text = '', header = '';
  for await (const piece of textPieces(FILE)) if (piece.header) header += piece.text; else text += piece.text;
  const a = await readPrint(FILE), b = await gcode(text + '\n' + header.replace(/^/gm, '; '));
  assert.deepEqual(a.x, b.x); assert.deepEqual(a.y, b.y); assert.deepEqual(a.kind, b.kind);
  assert.equal(a.layerList.length, b.layerList.length);
  assert.equal(a.totalTime, b.totalTime);
  assert.equal(a.colors[0], '#FF8000');
});

test('size, layers and schedule', async () => {
  const d = await readPrint(FILE);
  let g = [1e9, -1e9, 1e9, -1e9];
  for (let i = 1; i < d.x.length; i++) if (d.kind[i] && d.z[i] > 2) g = [Math.min(g[0], d.x[i]), Math.max(g[1], d.x[i]), Math.min(g[2], d.y[i]), Math.max(g[3], d.y[i])];
  assert.ok(Math.abs(g[1] - g[0] - 80) < 2 && Math.abs(g[3] - g[2] - 50) < 2, String(g));
  assert.ok(Math.abs(d.layerList.at(-1).z - 45) < .5);
  assert.ok(d.layerList.every((s, i, l) => !i || s.z > l[i - 1].z));
  for (let i = 1; i < d.t.length; i++) assert.ok(d.t[i] >= d.t[i - 1]);
  assert.ok(Math.abs(d.t.at(-1) - d.totalTime) < 1);
});

test('time of the print from percent and Z', async () => {
  const d = await readPrint(FILE), now = 1e9, s = d.layerList;
  assert.equal(scheduleTime(d, { percent: 0, percentSince: now, zmm: 112, zSince: now - 9e4 }, now), 0);
  assert.ok(scheduleTime(d, { percent: 0, percentSince: now - 9e5, zmm: s[0].z, zSince: now - 1e4 }, now) > 0);
  const a = scheduleTime(d, { percent: 40, percentSince: now, zmm: null }, now), b = scheduleTime(d, { percent: 40, percentSince: now - 5000, zmm: null }, now);
  assert.ok(Math.abs(b - a - 5) < .1);
  assert.ok(scheduleTime(d, { percent: 40, percentSince: now - 9e6, zmm: null }, now) <= d.percent[41] + d.totalTime * .01);
  const k = d.layerNo[moveIndex(a, d.t)], q = scheduleTime(d, { percent: 40, percentSince: now - 6000, zmm: s[k].z, zSince: now - 5000 }, now);
  assert.equal(d.layerNo[moveIndex(q, d.t)], k);
});

test('absolute E, G92, tool change, unreadable files', async () => {
  const d = await gcode('M82\nG92 E0\nG1 X10 Y10 Z.2 F600\nG1 X20 E1\nG1 X30 E.5\nT2\nG1 X40 E2\n');
  assert.deepEqual([...d.kind].slice(-4), [KIND.TRAVEL, KIND.OUTER, KIND.TRAVEL, KIND.OUTER]);
  assert.equal(d.tool.at(-1), 2);
  await assert.rejects(gcode('hello'));
  await assert.rejects(readPrint(FILE.subarray(0, 60000)));
});
