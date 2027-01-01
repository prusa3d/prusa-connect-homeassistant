import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from 'three';
import { ModelMotion } from '../src/motion.js';

function model(names, extras, { nested, zUp, fit = 2 } = {}) {
  const root = new THREE.Group(), holder = new THREE.Group(), upright = new THREE.Group();
  upright.add(root); holder.add(upright); holder.scale.setScalar(fit);
  if (zUp) upright.rotation.x = -Math.PI / 2;
  if (extras) root.userData.printer3d = extras;
  let parent = root;
  for (const n of names) {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(.4, .4, .4));
    mesh.name = n; mesh.position.set(.1, .2, .3); parent.add(mesh);
    if (nested) parent = mesh;
  }
  return [root, holder];
}
const place = (m, role) => { const o = m.parts[role].node; o.updateWorldMatrix(true, false); return new THREE.Vector3().setFromMatrixPosition(o.matrixWorld); };
/** How far a part is from where the model has it, without the fit into the view */
function travel(m, pos, role, tool) {
  const parts = Object.values(m.parts), now = parts.map(x => x.node.position.clone());
  for (const x of parts) x.node.position.copy(x.start);
  const before = place(m, role);
  parts.forEach((x, i) => x.node.position.copy(now[i]));
  m.moveTo(pos, tool, true);
  return place(m, role).sub(before).toArray().map(v => +(v / 2).toFixed(5) + 0);
}
const P = { x: 100, y: 50, z: 20 };

test('kinematics', () => {
  let m = new ModelMotion(...model(['Head_X', 'Gantry_Y', 'Bed_Z']), { fallbackMotion: 'bedslinger' });
  assert.equal(m.motionType, 'corexy');
  assert.deepEqual(travel(m, P, 'head'), [.1, 0, -.05]);
  assert.deepEqual(travel(m, P, 'gantry'), [0, 0, -.05]);
  assert.deepEqual(travel(m, P, 'bed'), [0, -.02, 0]);
  m = new ModelMotion(...model(['Print Head', 'Z_Gantry', 'Bed']));
  assert.equal(m.motionType, 'bedslinger');
  assert.deepEqual(travel(m, P, 'head'), [.1, .02, 0]);
  assert.deepEqual(travel(m, P, 'bed'), [0, 0, .05]);
  m = new ModelMotion(...model(['head', 'gantry', 'bed']), { fallbackMotion: 'gantry' });
  assert.deepEqual(travel(m, P, 'head'), [.1, .02, -.05]);
  assert.deepEqual(travel(m, P, 'bed'), [0, 0, 0]);
});

test('nested parts, Z up, other units', () => {
  let m = new ModelMotion(...model(['Gantry_Y', 'Head_X'], null, { nested: true }));
  assert.deepEqual(travel(m, P, 'head'), [.1, 0, -.05]);
  m = new ModelMotion(...model(['Head_X', 'Bed_Z'], null, { zUp: true }));
  assert.deepEqual(travel(m, P, 'head'), [.1, 0, -.05]);
  assert.deepEqual(travel(m, P, 'bed'), [0, -.02, 0]);
  const millimetres = model(['Head_X']);
  millimetres[0].children[0].geometry = new THREE.BoxGeometry(400, 400, 400);
  assert.equal(new ModelMotion(...millimetres).mmScale[0], 1);
});

test('calibration in the model, limits, tools, own settings', () => {
  const extras = { kinematics: 'corexy', scale: [.001, .0005, .001], home: [100, 0, 20], limits: [[0, 110], [0, 360], [0, 300]], tools: { 2: [.01, .02, .03] } };
  const [root, holder] = model(['Head_X', 'Bed_Z', 'Tool_1', 'Tool_2', 'Filament'], extras);
  let m = new ModelMotion(root, holder);
  assert.equal(m.filament.visible, true);
  assert.deepEqual(travel(m, { x: 130, y: 100, z: 20 }, 'head'), [.01, 0, -.05]);
  assert.equal(m.filament.visible, false);
  // Homing values far outside the build volume are ignored
  assert.deepEqual(travel(m, { x: -396, y: 100, z: -114.74 }, 'head'), [.01, 0, -.05]);
  assert.deepEqual(travel(m, { x: 110, y: 100, z: 20 }, 'tool2', 2), [.02, .02, -.02]);
  assert.deepEqual(travel(m, { x: 110, y: 100, z: 20 }, 'tool1', 2), [0, 0, 0]);
  m = new ModelMotion(root, holder, { overrides: { invert_x: true, offset_y: 10, scale: .002, node_bed: 'does not exist' } });
  assert.deepEqual(travel(m, { x: 110, y: 0, z: null }, 'head'), [-.02, 0, -.02]);
  assert.equal(m.parts.bed, undefined);
});

test('eased motion, missing values', () => {
  const m = new ModelMotion(...model(['Head_X', 'Bed_Z'])), x = [];
  m.moveTo({ x: 0, y: null, z: null }); m.moveTo({ x: 100, y: null, z: null });
  while (m.advance(1 / 60) && x.length < 600) x.push(m.parts.head.current.x);
  assert.ok(x[0] > 0 && x[0] < .02);
  assert.ok(x.every((v, i) => !i || v >= x[i - 1]));
  assert.ok(x.length < 200);
  m.moveTo({ x: null, y: null, z: null }, null, true);
  assert.ok(Math.abs(m.parts.head.current.x - .1) < 1e-9);
  const plain = new ModelMotion(...model(['Housing'])); plain.moveTo(P);
  assert.equal(plain.advance(.1), false);
});
