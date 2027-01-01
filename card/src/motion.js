// Live motion: turns X/Y/Z in millimetres into offsets of the model's parts
import * as THREE from 'three';

// Recognised node names (case, spaces and underscores do not matter)
const NODE_NAMES = {
  head: /^(headx|head|printhead|toolhead|xcarriage|carriagex)$/,
  gantry: /^(gantry|gantryy|gantryz|ygantry|zgantry|gantryyz|xaxis)$/,
  bed: /^(bed|bedy|bedz|ybed|zbed|heatbed|printbed)$/,
};
const OUTLIER = 50; // mm
const plainName = n => String(n || '').toLowerCase().replace(/[^a-z0-9]/g, '');

/** How a part moves with each kind of printer. x, y, z: travel of the nozzle in mm from its rest position. Returns [right, up, front] */
const MOTION_TYPES = {
  // Head moves in X and Y, the bed in Z (Prusa XL, CORE One, Bambu P1/X1, Voron Trident)
  corexy: { head: (x, y) => [x, 0, -y], gantry: (x, y) => [0, 0, -y], bed: (x, y, z) => [0, -z, 0] },
  // Head moves in X and Z, the bed in Y (Prusa MK3/MK4/MINI, Bambu A1, Ender 3)
  bedslinger: { head: (x, y, z) => [x, z, 0], gantry: (x, y, z) => [0, z, 0], bed: (x, y) => [0, 0, y] },
  // The whole gantry moves, the bed stands still (Voron 2.4)
  gantry: { head: (x, y, z) => [x, z, -y], gantry: (x, y, z) => [0, z, -y], bed: () => [0, 0, 0] },
};

export class ModelMotion {
  /**
   * root: the loaded model (gltf.scene), holder: the group that fits and turns it
   * fallbackMotion: kinematics of the recognised printer, overrides: config.motion
   */
  constructor(root, holder, { fallbackMotion, overrides = {} } = {}) {
    holder.updateMatrixWorld(true);
    let calibration = root.userData?.printer3d;
    if (!calibration) root.traverse(o => { calibration ??= o.userData?.printer3d; });
    calibration ||= {};
    this.parts = this._findParts(root, overrides);
    this.filament = root.getObjectByName('Filament');
    const names = plainName(this.parts.gantry?.node.name) + ' ' + plainName(this.parts.bed?.node.name);
    const fromNames = /gantryyz/.test(names) ? 'gantry' : /gantryz|zgantry|bedy|ybed/.test(names) ? 'bedslinger' : /gantryy|ygantry|bedz|zbed/.test(names) ? 'corexy' : null;
    this.motionType = [overrides.kinematics, calibration.kinematics, fromNames, fallbackMotion].find(b => MOTION_TYPES[b]) || 'corexy';

    const ownScale = Number(overrides.scale) || 0;
    const mmScale = ownScale ? [ownScale, ownScale, ownScale] : [calibration.scale].flat().map(Number).filter(Boolean);
    this.mmScale = mmScale.length === 3 ? mmScale : Array(3).fill(mmScale[0] || guessScale(root));
    this.home = ['x', 'y', 'z'].map((a, i) => Number(calibration.home?.[i] || 0) - Number(overrides['offset_' + a] || 0));
    this.sign = ['x', 'y', 'z'].map(a => (overrides['invert_' + a] ? -1 : 1));
    this.limits = ownScale ? null : calibration.limits;

    // From "right, up, front" to the coordinates of each part's parent node
    // Calibrated models may be turned, their axes turn along
    this.orientation = new THREE.Matrix3();
    if (calibration.scale) this.orientation.setFromMatrix4(new THREE.Matrix4().extractRotation(root.matrixWorld));
    const f = holder.scale.x;
    for (const t of Object.values(this.parts)) {
      t.basis = new THREE.Matrix3().setFromMatrix4(t.node.parent.matrixWorld).invert().multiply(this.orientation);
      t.start = t.node.position.clone();
      t.current = new THREE.Vector3(); t.target = new THREE.Vector3(); t.factor = f;
    }
    for (const [name, v] of Object.entries(calibration.tools || {})) {
      if (this.parts['tool' + name] && Array.isArray(v)) this.parts['tool' + name].dock = new THREE.Vector3(...v);
    }
    // Nested parts move with their parent, so only the difference is applied
    for (const t of Object.values(this.parts)) {
      for (let p = t.node.parent; p && !t.parentPart; p = p.parent) t.parentPart = Object.values(this.parts).find(x => x.node === p);
    }
  }

  _findParts(root, overrides) {
    const everything = [], parts = {};
    root.traverse(o => { if (o !== root && o.name) everything.push(o); });
    for (const [role, fieldName] of [['head', 'node_head'], ['gantry', 'node_gantry'], ['bed', 'node_bed']]) {
      const wanted = plainName(overrides[fieldName]);
      const node = everything.find(o => (wanted ? plainName(o.name) === wanted : NODE_NAMES[role].test(plainName(o.name))));
      if (node) parts[role] = { node };
    }
    for (const o of everything) {
      const nr = plainName(o.name).match(/^tool([1-9])$/)?.[1];
      if (nr && !parts['tool' + nr]) parts['tool' + nr] = { node: o };
    }
    return parts;
  }

  /** pos: { x, y, z } in mm or null per axis, tool: the active tool (1 to 5) or null */
  moveTo(pos, tool, immediately) {
    const travel = ['x', 'y', 'z'].map((a, i) => {
      let v = pos[a];
      const g = Array.isArray(this.limits?.[i]) ? this.limits[i] : null;
      // While homing, printers report values far outside the build volume. They count as missing.
      const nonsense = g && (v < g[0] - OUTLIER || v > g[1] + OUTLIER);
      if (v === null || v === undefined || nonsense) return this.lastOffset?.[i] ?? 0;   // the axis stays where it is
      if (g) v = Math.min(g[1], Math.max(g[0], v));
      return (v - this.home[i]) * this.mmScale[i] * this.sign[i];
    });
    this.lastOffset = travel;
    const kind = MOTION_TYPES[this.motionType];
    for (const [role, t] of Object.entries(this.parts)) {
      if (role.startsWith('tool')) {
        // The active tool hangs on the carriage, the others sit in their docks
        const isOn = role === 'tool' + tool && t.dock;
        t.target.set(...(isOn ? kind.head(...travel) : [0, 0, 0]));
        if (isOn) t.target.add(t.dock);
      } else t.target.set(...kind[role](...travel));
      if (immediately || !this.placed) t.current.copy(t.target);
    }
    this.placed = true;
    if (this.filament) this.filament.visible = false;   // the strand would hang in mid-air
    this._place();
  }

  /** One step of the eased motion. dt in seconds. Returns true while something still moves */
  advance(dt, speedFactor = 4) {
    let moving = false;
    const k = 1 - Math.exp(-dt * speedFactor), epsilon = this.mmScale[0] * .05;
    for (const t of Object.values(this.parts)) {
      if (t.current.distanceTo(t.target) > epsilon) { t.current.lerp(t.target, k); moving = true; } else t.current.copy(t.target);
    }
    this._place();
    return moving;
  }

  _place() {
    const v = new THREE.Vector3();
    for (const t of Object.values(this.parts)) {
      v.copy(t.current);
      if (t.parentPart) v.sub(t.parentPart.current);
      t.node.position.copy(t.start).add(v.multiplyScalar(t.factor).applyMatrix3(t.basis));
    }
  }
}

// Models come in metres (the glTF norm), centimetres or millimetres. A printer is 0.2 to 1.5 m large.
function guessScale(root) {
  const m = new THREE.Box3().setFromObject(root).getSize(new THREE.Vector3());
  // setFromObject measures the fitted model, so undo the fit
  const s = root.getWorldScale(new THREE.Vector3()).x / root.scale.x, g = Math.max(m.x, m.y, m.z) / (s || 1);
  return g > 150 ? 1 : g > 15 ? .1 : .001;
}
