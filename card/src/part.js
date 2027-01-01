// The part on the print bed: drawn from the print file, or a plain block
import * as THREE from 'three';
import { KIND, moveIndex } from './print-file.js';

const BEAD_LIMIT = 60000;      // as many beads as a tablet draws smoothly
const LIVE = 24000;
const BLOCK = 40;          // mm edge length without a print file
const DEFAULT_COLOR = '#ff8000';

export class PrintedPart {
  /** modelMotion: the model's kinematics, factor: the fit into the view, area: [width, depth] of the print area in mm */
  constructor(modelMotion, factor, area) {
    const bed = modelMotion.parts.bed?.node;
    if (!bed) throw new Error('the model has no node for the bed');
    this.area = area;
    this.group = new THREE.Group();
    this.group.name = 'Part';
    const current = bed.position.clone();
    bed.position.copy(modelMotion.parts.bed.start); bed.updateWorldMatrix(true, true);
    // Find the middle of the print sheet: look down at the middle of the bed
    const bounds = new THREE.Box3().setFromObject(bed, true), middle = bounds.getCenter(new THREE.Vector3());
    const ray = new THREE.Raycaster(new THREE.Vector3(middle.x, bounds.max.y + 1, middle.z), new THREE.Vector3(0, -1, 0));
    const hit = ray.intersectObject(bed, true)[0];
    if (hit) { new THREE.Box3().setFromObject(hit.object, true).getCenter(middle); middle.y = hit.point.y; } else middle.y = bounds.max.y;
    // Print coordinates (x right, y back, z up, mm) to the coordinates of the bed
    const s = modelMotion.mmScale.map((v, i) => v * factor * modelMotion.sign[i]), R = modelMotion.orientation;
    const axisVector = (x, y, z) => new THREE.Vector3(x, y, z).applyMatrix3(R);
    const world = new THREE.Matrix4().makeBasis(axisVector(s[0], 0, 0), axisVector(0, 0, -s[1]), axisVector(0, Math.abs(s[2]), 0)).setPosition(middle);
    world.multiply(new THREE.Matrix4().makeTranslation(-area[0] / 2, -area[1] / 2, 0));
    this.group.matrixAutoUpdate = false;
    this.group.matrix.copy(bed.matrixWorld).invert().multiply(world);
    bed.position.copy(current);
    bed.add(this.group);
    this.beadMaterial = new THREE.MeshStandardMaterial({ color: DEFAULT_COLOR, roughness: .62, metalness: 0 });
  }

  _clear() {
    for (const o of [...this.group.children]) { this.group.remove(o); o.geometry.dispose(); o.dispose?.(); }
    this.fixedMesh = this.live = this.block = this.print = null;
  }

  /** A plain block that grows with Z */
  showBlock(z) {
    if (!this.block) {
      this._clear();
      this.beadMaterial.color.set(DEFAULT_COLOR);
      this.block = new THREE.Mesh(new THREE.BoxGeometry(BLOCK, BLOCK, 1).translate(0, 0, .5), this.beadMaterial);
      this.block.position.set(this.area[0] / 2, this.area[1] / 2, 0);
      this.group.add(this.block);
    }
    this.block.scale.z = Math.max(1, z);
  }
  /** Path of the head above the block, t in seconds */
  blockPath(t, z) {
    const h = BLOCK / 2, triangle = (w, l) => { const q = ((w / l) % 2 + 2) % 2; return (q < 1 ? q : 2 - q) * 2 * h - h; };
    return { x: this.area[0] / 2 + triangle(t * 70, 2 * h), y: this.area[1] / 2 + triangle(t * 3, 2 * h), z };
  }

  showPrint(d) {
    this._clear();
    this.print = d;
    const multicolor = d.colors.filter(Boolean).length > 1;
    this.colors = d.colors.map(c => new THREE.Color(c || DEFAULT_COLOR));
    this.beadMaterial.color.set(multicolor ? '#ffffff' : d.colors.find(Boolean) || DEFAULT_COLOR);
    this.multicolor = multicolor;
    // Merge straight pieces, then layers if there are still too many
    let beads = this._beads(1, d.x.length, i => d.kind[i] === KIND.OUTER, .14);
    const merge = Math.ceil(beads.length / 2 / BEAD_LIMIT);
    if (merge > 1) beads = beads.filter((_, n) => d.layerNo[beads[n | 1]] % merge === merge - 1);
    this.beads = beads; this.merge = merge;
    this.fixedMesh = this._beadMesh(beads.length / 2);
    for (let n = 0; n < beads.length; n += 2) this._setBead(this.fixedMesh, n / 2, beads[n], beads[n + 1], merge);
    this.fixedMesh.count = 0;
    let largest = 0;
    for (let k = 0; k < d.layerList.length; k++) largest = Math.max(largest, (d.layerList[k + 1]?.from ?? d.x.length) - (d.layerList[Math.max(0, k - 1)].from));
    this.live = this._beadMesh(Math.min(LIVE, largest) + 1);
    this.liveBegin = -1;
  }
  // Pairs [start point, end point] of beads, angle: the allowed bend in radians
  _beads(from, until, take, angle) {
    const d = this.print, out = [];
    let a = -1, dx = 0, dy = 0;
    for (let i = from; i < until; i++) {
      if (!d.kind[i] || !take(i)) { a = -1; continue; }
      const x = d.x[i] - d.x[i - 1], y = d.y[i] - d.y[i - 1], l = Math.hypot(x, y) || 1;
      if (a >= 0 && d.kind[i] === d.kind[i - 1] && d.tool[i] === d.tool[i - 1] && d.layerNo[i] === d.layerNo[i - 1] && x / l * dx + y / l * dy > 1 - angle * angle / 2) { out[out.length - 1] = i; continue; }
      a = i - 1; dx = x / l; dy = y / l; out.push(a, i);
    }
    return out;
  }
  _beadMesh(amount) {
    const beadMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1).translate(0, 0, -.5), this.beadMaterial, Math.max(1, amount));
    beadMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    if (this.multicolor) beadMesh.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(beadMesh.instanceMatrix.count * 3).fill(1), 3);
    beadMesh.frustumCulled = false;
    this.group.add(beadMesh);
    return beadMesh;
  }
  _setBead(beadMesh, n, a, b, merge = 1, fraction = 1) {
    const d = this.print, x = (d.x[b] - d.x[a]) * fraction, y = (d.y[b] - d.y[a]) * fraction, l = Math.hypot(x, y), w = d.beadWidth[b], h = d.beadHeight[b] * merge;
    const c = l ? x / l : 1, s = l ? y / l : 0, m = beadMesh.instanceMatrix.array, o = n * 16, L = l + w * .8;
    m[o] = c * L; m[o + 1] = s * L; m[o + 2] = 0; m[o + 3] = 0;
    m[o + 4] = -s * w; m[o + 5] = c * w; m[o + 6] = 0; m[o + 7] = 0;
    m[o + 8] = 0; m[o + 9] = 0; m[o + 10] = Math.min(h, d.z[b]) || h; m[o + 11] = 0;
    m[o + 12] = d.x[a] + x / 2; m[o + 13] = d.y[a] + y / 2; m[o + 14] = d.z[b]; m[o + 15] = 1;
    if (this.multicolor) (this.colors[d.tool[b]] || this.colors[0]).toArray(beadMesh.instanceColor.array, n * 3);
  }

  /** Show the state at time t. Returns the nozzle's place in mm and the tool (from 0) */
  showTime(t) {
    const d = this.print, i = moveIndex(t, d.t), dt = d.t[i] - d.t[i - 1], fraction = dt > 0 ? Math.min(1, Math.max(0, (t - d.t[i - 1]) / dt)) : 1;
    const k = d.layerNo[i], begin = i < d.layerList[0].from ? 0 : d.layerList[Math.max(0, k - 1)].from;
    if (begin !== this.liveBegin) {
      this.liveBegin = begin; this.liveEnd = Math.max(1, begin); this.live.count = 0; this.liveN = 0;
      // Finished layers come from the fixed mesh, of which only the visible paths
      let a = 0, b = this.beads.length / 2;
      while (a < b) { const m = (a + b) >> 1; if (this.beads[m * 2 + 1] < begin) a = m + 1; else b = m; }
      this.fixedMesh.count = a;
    }
    if (i < this.liveEnd) { this.liveEnd = Math.max(1, begin); this.liveN = 0; }     // time went backwards
    const capacity = this.live.instanceMatrix.count - 1;
    let isNew = false;
    for (let j = this.liveEnd; j < i; j++) if (d.kind[j] && this.liveN < capacity) { this._setBead(this.live, this.liveN++, j - 1, j); isNew = true; }
    this.liveEnd = i;
    this.live.count = this.liveN;
    if (d.kind[i]) { this._setBead(this.live, this.liveN, i - 1, i, 1, fraction); this.live.count++; isNew = true; }
    if (isNew) { this.live.instanceMatrix.needsUpdate = true; if (this.multicolor) this.live.instanceColor.needsUpdate = true; }
    const interpolate = f => f[i - 1] + (f[i] - f[i - 1]) * fraction;
    return { x: interpolate(d.x), y: interpolate(d.y), z: interpolate(d.z), tool: d.tool[i] };
  }

  dispose() { this._clear(); this.group.removeFromParent(); this.beadMaterial.dispose(); }
}
