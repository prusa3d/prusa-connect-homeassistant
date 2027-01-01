import assert from 'node:assert/strict';
import test from 'node:test';
import {
  BUNDLED_FOLDER, activeNozzle, deviceEntities, durationText, findEntities, findPrinters, findTools, modelUrls, motionType, position,
  printFileUrls, remainingMinutes, stateOf, targetOfNozzle, toolList,
} from '../src/printers.js';
import { LANGUAGES, setLanguage, t } from '../src/i18n.js';
import { hass } from './mock.js';

const OWN = '/local/3d_models/';
const DEFAULT = 'default_printer.glb';
const files = (maker, model, name = 'Printer', platform) =>
  modelUrls({}, { maker, model, name, originalName: name }, platform ? [{ entity_id: 'sensor.x', platform }] : []).map(x => x.replace(OWN, ''));

test('model names', () => {
  for (const [input, file] of [
    [['Bambu Lab', 'P1S'], 'bambu_lab_p1s.glb'], [['Bambu Lab', 'A1'], 'bambu_lab_a1.glb'], [['Bambu Lab', 'A1MINI'], 'bambu_lab_a1_mini.glb'],
    [['Bambu Lab', 'X1C'], 'bambu_lab_x1c.glb'], [['Bambu Lab', 'X1 Carbon'], 'bambu_lab_x1c.glb'], [['Bambu Lab', 'H3C'], 'bambu_lab_h3c.glb'],
    [['Prusa', 'MK4'], 'prusa_mk4.glb'], [['Prusa Research', 'MK4S'], 'prusa_mk4s.glb'], [['Prusa', 'MK3.5S'], 'prusa_mk3_5.glb'],
    [['Prusa', 'MK3.9'], 'prusa_mk3_9.glb'], [['Prusa', 'i3 MK3S+'], 'prusa_mk3s.glb'], [['Prusa', 'CoreOne'], 'prusa_core_one.glb'],
    [['Prusa', 'CORE One L'], 'prusa_core_one_l.glb'], [['', 'CoreOne', 'x', 'prusa_connect'], 'prusa_core_one.glb'],
    [['Prusa', '', 'My XL', 'prusalink'], 'prusa_xl.glb'], [['', '', 'Voron 2.4 350', 'moonraker'], 'voron_2_4.glb'],
    [['Creality', 'Ender-3 V2'], 'creality_ender_3.glb'], [['Sovol', 'SV08'], 'sovol_sv08.glb'], [['', '', 'Workshop A1'], DEFAULT],
  ]) {
    const urls = files(...input);
    assert.equal(urls[0], file, input.join());
    assert.equal(urls.at(-1), BUNDLED_FOLDER + DEFAULT);
  }
  // Only the CORE One has a bundled model, every other printer ends at the default one
  assert.ok(files('Prusa', 'CoreOne').includes(BUNDLED_FOLDER + 'prusa_core_one.glb'));
  assert.deepEqual(files('Prusa', 'MK4S'), ['prusa_mk4s.glb', 'prusa_mk4.glb', DEFAULT, BUNDLED_FOLDER + DEFAULT]);
});

test("the user's own model wins", () => {
  assert.deepEqual(modelUrls({ model_file: '/local/x.glb?v=2' }, null), ['/local/x.glb?v=2', OWN + DEFAULT, BUNDLED_FOLDER + DEFAULT]);
  assert.deepEqual(modelUrls({ model_file: 'foo', model_dir: '/local/m' }, null), ['/local/m/foo.glb', '/local/m/' + DEFAULT, BUNDLED_FOLDER + DEFAULT]);
});

test('entities of several integrations', () => {
  const roles = id => findEntities(hass, id);
  assert.equal(roles('bambu').status, 'sensor.p1s_druckstatus');
  assert.equal(roles('bambu').stop, 'button.p1s_druck_stoppen');
  assert.equal(roles('voron').status, 'sensor.voron_print_state');
  assert.equal(roles('voron').stop, 'button.voron_cancel_print');
  assert.deepEqual(roles('voron').nozzle_target, ['number.voron_extruder_target']);
  assert.equal(roles('voron').camera, 'camera.voron_webcam');
  assert.equal(roles('xl').nozzle.length, 5);
  assert.equal(activeNozzle(hass, roles('xl').nozzle).id, 'sensor.xl_tool_4_nozzle_temperature');
  const octo = roles('octo');
  assert.equal(octo.status, 'sensor.octoprint_current_state');
  assert.equal(octo.progress, 'sensor.octoprint_job_percentage');
  assert.deepEqual(octo.nozzle, ['sensor.octoprint_actual_tool0_temp']);
  assert.equal(octo.bed_target, 'sensor.octoprint_target_bed_temp');
  assert.equal(octo.file, 'sensor.octoprint_current_file');
  assert.equal(octo.pause, 'button.octoprint_pause_job');
  assert.deepEqual(findPrinters(hass).sort(), ['bambu', 'core', 'mk35', 'octo', 'voron', 'xl']);
});

test('fallback patterns understand English and German ids', () => {
  const only = (id, attributes = {}) => ({ entities: { [id]: { entity_id: id, device_id: 'd' } }, states: { [id]: { entity_id: id, state: '1', attributes } } });
  for (const [id, role] of [['sensor.my_drucker_status', 'status'], ['sensor.my_printer_state', 'status'], ['sensor.my_file_name', 'file'], ['sensor.my_dateiname', 'file'],
    ['button.my_pause_druck', 'pause'], ['button.my_resume_print', 'resume'], ['button.my_cancel_job', 'stop'], ['button.my_stop_druck', 'stop']]) {
    assert.equal([findEntities(only(id), 'd')[role]].flat()[0], id, id);
  }
});

test('times and states', () => {
  const s = (state, unit) => ({ state, attributes: { unit_of_measurement: unit } });
  assert.equal(remainingMinutes(s('5400', 's')), 90);
  assert.equal(remainingMinutes(s('1.5', 'h')), 90);
  assert.equal(remainingMinutes(s('unknown'), s('2026-01-01T01:00:00Z'), Date.parse('2026-01-01T00:00:00Z')), 60);
  assert.equal(remainingMinutes(s('unknown')), null);
  assert.equal(durationText(90), '1 h 30 min');
  assert.equal(durationText(59.7), '1 h 00 min');
  assert.equal(stateOf(s('RUNNING')), 'printing');
  assert.equal(stateOf(s('error')), 'error');
  assert.equal(stateOf(s('something new')), 'other');
  assert.equal(stateOf(undefined), 'offline');
});

test('a printer with 1, 2 or 5 tools', () => {
  const xl = Object.values(hass.entities).filter(e => e.device_id === 'xl'), tools = findTools(xl), { nozzle, nozzle_target } = findEntities(hass, 'xl');
  const info = { maker: 'Prusa', model: 'XL', name: 'XL', originalName: '' };
  assert.deepEqual(tools.map(x => x.nr), [1, 2, 3, 4, 5]);
  const first = n => modelUrls({}, info, xl.filter(e => !(e.translation_key === 'active' && Number(e.entity_id.match(/tool_(\d)/)[1]) > n)))[0].replace(OWN, '');
  assert.deepEqual([5, 2, 1, 0].map(first), ['prusa_xl_5t.glb', 'prusa_xl_2t.glb', 'prusa_xl_1t.glb', 'prusa_xl.glb']);
  const picked = nr => ({ states: { ...hass.states, ...Object.fromEntries(tools.map(x => [x.id, { state: x.nr === nr ? 'on' : 'off' }])) } });
  for (const n of [1, 2, 3, 4, 5]) {
    const active = activeNozzle(picked(n), nozzle, tools);
    assert.deepEqual(active, { id: `sensor.xl_tool_${n}_nozzle_temperature`, tool: n });
    assert.equal(targetOfNozzle(active.id, nozzle_target), `number.xl_tool_${n}_nozzle_target_temperature`);
  }
  assert.deepEqual(activeNozzle(picked(0), nozzle, tools), { id: 'sensor.xl_tool_1_nozzle_temperature', tool: 1 });
  assert.equal(activeNozzle(picked(1), nozzle.slice(0, 1), tools.slice(0, 1)).tool, null);
  // MMU slots are no tools
  assert.equal(findTools([{ entity_id: 'binary_sensor.mk4_tool_1_slot_2_active', translation_key: 'slot_active' },
    { entity_id: 'binary_sensor.mk4_tool_1_slot_2_active' }, { entity_id: 'binary_sensor.xl_tool_3_active' }]).length, 1);
});

test('tool bar, also with translated entity ids', () => {
  const show = (h, id) => { const l = deviceEntities(h, id); return toolList(h, l, findTools(l), findEntities(h, id)); };
  const xl = show(hass, 'xl');
  assert.deepEqual(xl.map(w => w.isActive), [false, true, false, false, false]);
  assert.deepEqual(xl[3], { nr: 4, id: 'binary_sensor.xl_1002_serial_tool_4_active', isActive: false, material: 'sensor.xl_tool_4_material',
    actual: 'sensor.xl_tool_4_nozzle_temperature', target: 'number.xl_tool_4_nozzle_target_temperature' });
  assert.deepEqual(show(hass, 'core'), []);
  const german = id => id.replace(/tool_(\d)/, 'werkzeug_$1').replace('_active', '_aktiv').replace('nozzle_target_temperature', 'duse_zieltemperatur').replace('nozzle_temperature', 'dusentemperatur');
  const h = { ...hass, entities: {}, states: {} };
  for (const e of Object.values(hass.entities)) { h.entities[german(e.entity_id)] = { ...e, entity_id: german(e.entity_id) }; h.states[german(e.entity_id)] = hass.states[e.entity_id]; }
  assert.equal(show(h, 'xl')[1].actual, 'sensor.xl_werkzeug_2_dusentemperatur');
});

test('print file addresses', () => {
  const c = { device_id: 'xl' };
  assert.deepEqual(printFileUrls(c, 'a b.bgcode', 'prusa_connect'), ['/api/prusa_connect/print_file/xl?name=a%20b.bgcode', '/local/print_files/a%20b.bgcode']);
  assert.deepEqual(printFileUrls(c, 'a.gcode', 'bambu_lab'), ['/local/print_files/a.gcode']);
  assert.deepEqual(printFileUrls(c, '', 'bambu_lab'), []);
  const e = { entities: { a: { entity_id: 'sensor.xl_print_file', device_id: 'xl', platform: 'prusa_connect', translation_key: 'print_file' } } };
  assert.deepEqual(deviceEntities(e, 'xl'), []);
});

test('position and kinematics per printer', () => {
  for (const d of ['core', 'xl', 'voron']) assert.deepEqual(position(hass, findEntities(hass, d)), { x: 125, y: 110, z: .2 }, d);
  assert.deepEqual(position(hass, findEntities(hass, 'bambu')), { x: null, y: null, z: null });
  const kind = (maker, model) => motionType({ maker, model, name: '', originalName: '' });
  assert.deepEqual([kind('Prusa', 'MK3.5'), kind('Bambu Lab', 'A1 mini'), kind('Prusa', 'XL'), kind('Bambu Lab', 'P1S'), kind('Voron', '2.4')],
    ['bedslinger', 'bedslinger', 'corexy', 'corexy', 'gantry']);
});

test('languages have the same keys and placeholders', () => {
  const holes = text => (text.match(/\{\w+\}/g) || []).sort().join();
  for (const [name, texts] of Object.entries(LANGUAGES)) {
    assert.deepEqual(Object.keys(texts).sort(), Object.keys(LANGUAGES.en).sort(), name);
    for (const key of Object.keys(texts)) assert.equal(holes(texts[key]), holes(LANGUAGES.en[key]), name + ' ' + key);
  }
  setLanguage({ locale: { language: 'de-CH' } }); assert.equal(t('of', { n: 3 }), 'von 3');
  setLanguage({ locale: { language: 'fr' } }); assert.equal(t('of', { n: 3 }), 'of 3');
  assert.equal(t('help.nothing', null, null), null);
});
