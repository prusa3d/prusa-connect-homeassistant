// 3D view: loads a GLB, fits it into the view and renders only when something changes
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { ModelMotion } from './motion.js';
import { PrintedPart } from './part.js';
import { readPrint, scheduleTime, moveIndex } from './print-file.js';
import { t } from './i18n.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';

const VIEW_DIRECTION = new THREE.Vector3(-.5, .38, .87).normalize();

function disposeAll(object3d) {
  object3d?.traverse(o => {
    o.geometry?.dispose();
    for (const m of [o.material].flat().filter(Boolean)) {
      for (const v of Object.values(m)) if (v?.isTexture) v.dispose();
      m.dispose();
    }
  });
}

// A few thousand points of the surface, to fit the model into the view
function samplePoints(object3d) {
  object3d.updateMatrixWorld(true);
  const meshes = [], points = [];
  object3d.traverse(o => { if (o.isMesh) meshes.push(o); });
  const total = meshes.reduce((n, o) => n + o.geometry.attributes.position.count, 0), advance = Math.max(1, Math.floor(total / 6000));
  for (const o of meshes) {
    const pos = o.geometry.attributes.position;
    for (let i = 0; i < pos.count; i += advance) points.push(new THREE.Vector3().fromBufferAttribute(pos, i).applyMatrix4(o.matrixWorld));
  }
  return points;
}

export class Viewer {
  constructor(stage) {
    this.stage = stage;
    const canvas = (this.canvas = document.createElement('canvas'));
    canvas.tabIndex = -1;
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', t('model_label'));
    const r = (this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true }));
    stage.prepend(canvas);
    r.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    r.toneMapping = THREE.NeutralToneMapping;
    this.scene = new THREE.Scene();
    const pm = new THREE.PMREMGenerator(r), area = new RoomEnvironment();
    this.envMap = pm.fromScene(area, .03);
    this.scene.environment = this.envMap.texture;
    area.dispose(); pm.dispose();
    for (const [x, y, z, strength] of [[-.8, 1.4, 1.2, 2], [1.2, .8, -.8, 1.4]]) {
      const l = new THREE.DirectionalLight(0xffffff, strength);
      l.position.set(x, y, z); this.scene.add(l);
    }
    this.camera = new THREE.PerspectiveCamera(32, 1, .05, 20);
    const c = (this.controls = new OrbitControls(this.camera, canvas));
    c.enablePan = false; c.enableDamping = true; c.maxPolarAngle = Math.PI * .53; c.autoRotateSpeed = .8;
    c.addEventListener('change', () => this.requestRender());
    canvas.style.touchAction = 'pan-y';   // the dashboard still scrolls by finger
    let isActive = false;                     // the wheel zooms only after a click into the model
    canvas.addEventListener('pointerdown', () => { isActive = true; this.touched = true; this.requestRender(); });
    canvas.addEventListener('pointerleave', () => { isActive = false; });
    canvas.addEventListener('wheel', e => { if (!isActive) e.stopImmediatePropagation(); }, { capture: true });
    canvas.addEventListener('dblclick', () => this.resetView());
    this.inView = true;
    this.ro = new ResizeObserver(() => this.resize()); this.ro.observe(stage);
    this.io = new IntersectionObserver(e => { this.inView = e.at(-1).isIntersecting; this.requestRender(); });
    this.io.observe(stage);
    this.resize();
  }

  set rotating(isOn) {
    this.controls.autoRotate = !!isOn && !matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.requestRender();
  }

  /** Tries the addresses one after another. Returns { url, errors: [{ url, reason }] } */
  async load(urls, { turn = 0, zUp = false, fallbackMotion, motion } = {}) {
    const run = (this.run = {}), errors = [];
    for (const url of urls) {
      let gltf;
      try {
        // no-cache only asks whether the file has changed (Home Assistant lets browsers keep it for 31 days)
        const reply = await fetch(url, { cache: 'no-cache' });
        if (!reply.ok) throw Object.assign(new Error('HTTP ' + reply.status), { missing: reply.status === 404 });
        const payload = await reply.arrayBuffer();
        gltf = await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
          .parseAsync(payload, THREE.LoaderUtils.extractUrlBase(url));
      } catch (e) {
        errors.push({ url, missing: !!e.missing, reason: e.message });
        if (this.run !== run) return null;
        continue;
      }
      if (this.run !== run) { disposeAll(gltf.scene); return null; }
      this.showModel(gltf.scene, turn, zUp);
      this.motion({ fallbackMotion, overrides: motion });
      return { url, errors };
    }
    this.showModel(null);
    return { url: null, errors };
  }

  showModel(model, turn, zUp) {
    if (this.model) { this.scene.remove(this.model); disposeAll(this.model); }
    this.model = this.modelMotion = this.part = null;
    if (model) {
      model.traverse(o => {
        for (const m of [o.material].flat()) if (m?.transparent) { m.depthWrite = false; o.renderOrder = 2; }
      });
      // Any scale and origin: center it, longest edge = 1
      const upright = new THREE.Group(), turned = new THREE.Group(), holder = new THREE.Group();
      upright.add(model); turned.add(upright); holder.add(turned);
      if (zUp) upright.rotation.x = -Math.PI / 2;
      turned.rotation.y = THREE.MathUtils.degToRad(Number(turn) || 0);
      const box = new THREE.Box3().setFromObject(holder), middle = box.getCenter(new THREE.Vector3());
      const extent = box.getSize(new THREE.Vector3()), f = 1 / (Math.max(extent.x, extent.y, extent.z) || 1);
      turned.position.copy(middle).multiplyScalar(-1);
      holder.scale.setScalar(f);
      this.model = holder; this.root = model;
      this.scene.add(holder);
      this.points = samplePoints(holder);
      this.resetView();
    }
    this.requestRender();
  }

  /** Set the kinematics up again, for example after the calibration changed */
  motion({ fallbackMotion, overrides } = {}) {
    if (!this.model) return;
    this.part?.dispose(); this.part = null;
    if (this.modelMotion) for (const t of Object.values(this.modelMotion.parts)) t.node.position.copy(t.start);
    if (this.modelMotion?.filament) this.modelMotion.filament.visible = true;
    this.modelMotion = null;
    if (overrides?.enabled === false) return this.requestRender();
    try { this.modelMotion = new ModelMotion(this.root, this.model, { fallbackMotion, overrides }); } catch (e) { console.warn('prusa-connect-printer-card: no motion', e); }
    if (this.pos) this.position(this.pos, this.tool);
    if (this.snapshot) this.setPrint(this.snapshot);
    this.requestRender();
  }

  /**
   * The running print or null. snapshot: { cacheKey, urls, area, percent, percentSince, z, zSince, isRunning, finished, speedFactor }
   * Returns 'file' (the real part), 'block' (simplified) or '' (no part visible)
   */
  setPrint(snapshot) {
    this.snapshot = snapshot;
    if (!snapshot) { this.reading = this.parsedPrint = null; this.lastTime = 0; }
    else if (this.reading?.cacheKey !== snapshot.cacheKey || (this.reading.missing && Date.now() - this.reading.at > 60000)) this._readFile(snapshot);
    if (!snapshot || !this.modelMotion) { this.part?.dispose(); this.part = null; this.requestRender(); return ''; }
    try { this.part ??= new PrintedPart(this.modelMotion, this.model.scale.x, snapshot.area); }
    catch (e) { return ''; }                       // a model without a moving bed
    if (this.parsedPrint) { if (this.part.print !== this.parsedPrint) this.part.showPrint(this.parsedPrint); }
    else {
      // Homing moves Z far up. Only a value that stays counts as the height of the part.
      const steady = snapshot.zSince !== null && Date.now() - snapshot.zSince > 12000;
      if (this.heightFor !== snapshot.cacheKey) { this.heightFor = snapshot.cacheKey; this.partHeight = null; }
      if (snapshot.isRunning && snapshot.z !== null && (steady || (this.partHeight === null ? snapshot.percent >= 3 : snapshot.z > this.partHeight && snapshot.z < this.partHeight + 3))) this.partHeight = snapshot.z;
      if (this.partHeight === null || this.reading?.isRunning) { this.part.group.visible = false; this.requestRender(); return ''; }
      this.part.showBlock(this.partHeight);
    }
    this.part.group.visible = true;
    this._printStep(true);
    this.requestRender();
    return this.parsedPrint ? 'file' : 'block';
  }
  /** The current layer of the print file: { nr, from, z } or null */
  layerNo() {
    const d = this.parsedPrint;
    if (!d || !this.part?.print || !(this.lastTime > 0)) return null;
    const n = d.layerNo[moveIndex(this.lastTime, d.t)];
    return { nr: n + 1, from: d.layerList.length, z: d.layerList[n]?.z };
  }
  async _readFile({ cacheKey, urls, fetcher = fetch }) {
    const reading = (this.reading = { cacheKey, isRunning: true, at: Date.now() });
    this.parsedPrint = null;
    for (const url of urls) {
      try {
        const a = await (url.startsWith('/api/') ? fetcher : fetch)(url, { cache: 'no-cache' });
        if (!a.ok && url.startsWith('/api/')) { reading.reason = (await a.json().catch(() => ({}))).code; continue; }
        if (!a.ok) { if (a.status !== 404) throw new Error('HTTP ' + a.status); continue; }
        const d = await readPrint(await a.arrayBuffer(), { aborted: () => this.reading !== reading || !this.renderer });
        if (!d || this.reading !== reading) return;
        this.parsedPrint = d; this.lastTime = 0;
        break;
      } catch (e) { console.warn('prusa-connect-printer-card: print file not readable', url, e.message); }
      if (this.reading !== reading) return;
    }
    reading.isRunning = false; reading.missing = !this.parsedPrint; reading.at = Date.now();
    this.onPrintFile?.();
  }
  /** Bring part and head to the state of now. Returns true while something moves */
  _printStep() {
    const s = this.snapshot, part = this.part;
    if (!s || !part?.group.visible) return false;
    let spot;
    if (part.print) {
      if (s.isRunning || !this.lastTime) this.lastTime = s.finished ? part.print.totalTime : scheduleTime(part.print, { percent: s.percent, percentSince: s.percentSince, zmm: s.z, zSince: s.zSince }, Date.now(), s.speedFactor);
      if (s.finished) this.lastTime = part.print.totalTime;
      spot = part.showTime(this.lastTime);
      if (this.lastTime <= 0) return false;        // still preparing, the sensors count
    } else if (s.isRunning) spot = part.blockPath(performance.now() / 1000, this.partHeight);
    if (!s.isRunning || !spot) return false;
    this.modelMotion.moveTo(spot, this.tool, false);
    return !matchMedia('(prefers-reduced-motion: reduce)').matches;
  }
  /** New sensor values. Without a single one the model rests. */
  position(pos, tool) {
    this.pos = pos; this.tool = tool;
    if (!this.modelMotion || (!this.modelMotion.placed && !tool && Object.values(pos).every(v => v === null))) return;
    if (this.snapshot?.isRunning && this.part?.group.visible && !(this.part.print && !this.lastTime)) return;   // while printing the path leads
    this.modelMotion.moveTo(pos, tool, matchMedia('(prefers-reduced-motion: reduce)').matches);
    this.requestRender();
  }

  resetView() {
    if (!this.model) return;
    this.touched = false;
    const { width: b, height: h } = this.stage.getBoundingClientRect();
    if (!b || !h) return;
    // The smallest distance that shows the whole model; on both sides there is room for the values
    const factor = !this.sideMargin || b < 700 ? 1 : b < 900 ? 1.2 : b < 1200 ? 1.4 : 1.6;
    const capacity = b >= 560 ? Math.max(.4, (b - 330 * factor) / b) : .94;
    const t = Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)), ty = t * .92, tx = t * (b / h) * capacity;
    const right = new THREE.Vector3(0, 1, 0).cross(VIEW_DIRECTION).normalize(), upper = VIEW_DIRECTION.clone().cross(right);
    let dist = 0;
    for (const p of this.points) {
      dist = Math.max(dist, p.dot(VIEW_DIRECTION) + Math.max(Math.abs(p.dot(right)) / tx, Math.abs(p.dot(upper)) / ty));
    }
    this.controls.minDistance = dist * .35; this.controls.maxDistance = dist * 2;
    this.controls.target.set(0, 0, 0);
    this.camera.position.copy(VIEW_DIRECTION).multiplyScalar(dist);
    this.controls.update();
    this.requestRender();
  }

  resize() {
    const { width: b, height: h } = this.stage.getBoundingClientRect();
    if (!b || !h) return;
    this.renderer.setSize(b, h, false);
    this.camera.aspect = b / h; this.camera.updateProjectionMatrix();
    if (!this.touched) this.resetView();
    this.requestRender();
  }

  requestRender() {
    if (this.frameRequest || !this.renderer || !this.inView) return;
    this.frameRequest = requestAnimationFrame(t => {
      this.frameRequest = 0;
      if (!this.renderer || !this.inView) return;
      const printing = !!(this.snapshot?.isRunning && this.part);
      if (printing && this.lastFrame && t - this.lastFrame < 30) return this.requestRender();       // 30 frames a second are enough
      const isActive = printing && this._printStep();
      const dt = this.lastFrame ? Math.min((t - this.lastFrame) / 1000, .1) : .016;
      const easing = this.modelMotion?.placed && this.modelMotion.advance(dt, isActive ? 12 : 4);
      const again = this.controls.update() || easing || isActive;
      this.renderer.render(this.scene, this.camera);
      this.lastFrame = again || this.controls.autoRotate ? t : 0;
      if (this.lastFrame) this.requestRender();
    });
  }

  dispose() {
    this.run = this.reading = this.snapshot = null;
    this.part?.dispose();
    cancelAnimationFrame(this.frameRequest);
    this.ro.disconnect(); this.io.disconnect(); this.controls.dispose();
    disposeAll(this.model); this.envMap.dispose();
    this.renderer.dispose(); this.renderer.forceContextLoss();
    this.renderer = null;
    this.canvas.remove();
  }
}
