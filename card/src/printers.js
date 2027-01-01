// Recognises printer models and maps entities to roles (no UI, testable on its own)

// The user's own models are in MODEL_FOLDER and win. The bundled ones sit next to the card in the integration.
export const MODEL_FOLDER = '/local/3d_models/';
export const BUNDLED_FOLDER = new URL('3d_models/', import.meta.url).pathname;
const BUNDLED_FILES = ['prusa_core_one.glb', 'default_printer.glb'];
export const DEFAULT_MODEL = 'default_printer.glb';

// ---------------------------------------------------------------------------
// 1. Printer model -> GLB file
// Order matters: the first match wins, so the more specific patterns come first.
// Patterns see simplified text (lower case, only letters, digits and spaces).
// ---------------------------------------------------------------------------
const PRINTER_MODELS = [
  { brand: 'bambu', pattern: /\bx1 ?e\b/, fileName: 'bambu_lab_x1e' },
  { brand: 'bambu', pattern: /\bx1( ?c| carbon)?\b/, fileName: 'bambu_lab_x1c' },
  { brand: 'bambu', pattern: /\bp1 ?s\b/, fileName: 'bambu_lab_p1s' },
  { brand: 'bambu', pattern: /\bp1 ?p\b/, fileName: 'bambu_lab_p1p' },
  { brand: 'bambu', pattern: /\bp2 ?s\b/, fileName: 'bambu_lab_p2s' },
  { brand: 'bambu', pattern: /\ba1 ?mini\b/, fileName: 'bambu_lab_a1_mini' },
  { brand: 'bambu', pattern: /\ba1\b/, fileName: 'bambu_lab_a1' },
  { brand: 'bambu', pattern: /\bh2 ?d( ?pro)?\b/, fileName: 'bambu_lab_h2d' },
  { brand: 'bambu', pattern: /\bh2 ?s\b/, fileName: 'bambu_lab_h2s' },
  { brand: 'bambu', pattern: /\bh2 ?c\b/, fileName: 'bambu_lab_h2c' },
  { brand: 'prusa', pattern: /\bcore ?one ?l\b/, fileName: 'prusa_core_one_l' },
  { brand: 'prusa', pattern: /\bcore ?one\b/, fileName: 'prusa_core_one' },
  { brand: 'prusa', pattern: /\bxl\b/, fileName: 'prusa_xl' },
  { brand: 'prusa', pattern: /\bmk ?4 ?s\b/, fileName: 'prusa_mk4s', fallback: 'prusa_mk4' },
  { brand: 'prusa', pattern: /\bmk ?4\b/, fileName: 'prusa_mk4', fallback: 'prusa_mk4s' },
  { brand: 'prusa', pattern: /\bmk ?3 9 ?s?\b/, fileName: 'prusa_mk3_9' },
  { brand: 'prusa', pattern: /\bmk ?3 5 ?s?\b/, fileName: 'prusa_mk3_5' },
  { brand: 'prusa', pattern: /\bmk ?3 ?s?\b/, fileName: 'prusa_mk3s' },
  { brand: 'prusa', pattern: /\bmini\b/, fileName: 'prusa_mini' },
  { brand: 'voron', pattern: /\b(2 4|v2)\b/, fileName: 'voron_2_4' },
  { brand: 'voron', pattern: /\btrident\b/, fileName: 'voron_trident' },
  { brand: 'voron', pattern: /\b(v ?0|0 [12])\b/, fileName: 'voron_v0' },
  { brand: 'voron', pattern: /\bswitchwire\b/, fileName: 'voron_switchwire' },
  { brand: 'creality', pattern: /\bk1 ?max\b/, fileName: 'creality_k1_max' },
  { brand: 'creality', pattern: /\bk1 ?c?\b/, fileName: 'creality_k1' },
  { brand: 'creality', pattern: /\bk2( ?plus)?\b/, fileName: 'creality_k2_plus' },
  { brand: 'creality', pattern: /\bender ?3\b/, fileName: 'creality_ender_3' },
];
const BRANDS = [
  ['bambu', /\bbambu/], ['prusa', /\bprusa/], ['voron', /\bvoron\b/], ['creality', /\b(creality|ender)\b/],
];
// These integrations belong to one brand, even when the device names no manufacturer
const BRAND_OF_PLATFORM = { bambu_lab: 'bambu', prusalink: 'prusa' };
// Here the device names only the software, not the printer
const SOFTWARE_ONLY = /^(moonraker|octoprint|klipper|mainsail|fluidd)$/i;

const simplify = t => String(t ?? '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

/** Manufacturer, model and name of a device from hass.devices */
export function deviceInfo(hass, deviceId) {
  const d = hass?.devices?.[deviceId];
  if (!d) return null;
  const real = t => (t && !SOFTWARE_ONLY.test(t) ? t : '');
  return {
    maker: real(d.manufacturer), model: real(d.model),
    name: d.name_by_user || d.name || '', originalName: d.name || '',
  };
}

/** The matching row of PRINTER_MODELS or null. The model field goes first, then the name is searched. */
export function recogniseModel(info, platform) {
  if (!info) return null;
  const allText = simplify([info.maker, info.model, info.name, info.originalName].join(' '));
  const brand = BRANDS.find(([, m]) => m.test(simplify(info.maker + ' ' + info.model)))?.[0]
    || (!info.maker && BRAND_OF_PLATFORM[platform])
    || BRANDS.find(([, m]) => m.test(allText))?.[0]
    || (!info.maker && platform === 'prusa_connect' && 'prusa');
  if (!brand) return null;
  for (const text of [info.model, info.name, info.originalName].map(simplify)) {
    const hit = text && PRINTER_MODELS.find(m => m.brand === brand && m.pattern.test(text));
    if (hit) return hit;
  }
  return null;
}

/** Kinematics of the recognised printer: bed slinger, moving gantry or CoreXY */
export function motionType(info, registryEntries = []) {
  const fileName = recogniseModel(info, registryEntries[0]?.platform)?.fileName;
  if (/^prusa_(mk|mini)|_a1(_mini)?$|ender|switchwire/.test(fileName)) return 'bedslinger';
  if (fileName === 'voron_2_4') return 'gantry';
  return fileName ? 'corexy' : undefined;
}

/** Tools of a device from binary_sensor.*_tool_N_active, sorted: [{ nr, id }]. MMU slots do not count. */
export function findTools(items = []) {
  return items.filter(e => e.entity_id.startsWith('binary_sensor.')
    && (e.translation_key ? e.translation_key === 'active' : /(tool|werkzeug)_?\d+_(active|aktiv)$/.test(e.entity_id)))
    .map(e => ({ id: e.entity_id, nr: Number(toolNumber(e.entity_id)) || 0 }))
    .sort((a, b) => a.nr - b.nr)
    .map((w, i) => ({ ...w, nr: w.nr || i + 1 }));
}
/** Variant of the Prusa XL by its number of tools: 1, 2 or 5 (0 = unknown) */
export const xlVariant = amount => (amount > 2 ? 5 : amount);

/** Model addresses to try one after another. registryEntries: the device's registry entries */
export function modelUrls(config, info, registryEntries = []) {
  const platform = registryEntries[0]?.platform;
  let folder = (config.model_dir || MODEL_FOLDER).trim();
  if (!folder.endsWith('/')) folder += '/';
  const fileName = name => {
    if (!/\.(glb|gltf)(\?.*)?$/i.test(name)) name += '.glb';
    return /^(https?:)?\//i.test(name) ? name : folder + name;
  };
  const items = [];
  const chosen = config.model_file?.trim();
  const hit = recogniseModel(info, platform);
  if (chosen) items.push(chosen);
  else if (hit?.fileName === 'prusa_xl') {
    const n = xlVariant(findTools(registryEntries).length);
    items.push(n && `prusa_xl_${n}t`, 'prusa_xl');
  } else if (hit) items.push(hit.fileName, hit.fallback);
  else if (info?.model) {
    // Unknown model: the file name comes from manufacturer and model, for example sovol_sv08.glb
    const h = simplify(info.maker), m = simplify(info.model);
    items.push((m.startsWith(h) ? m : h + ' ' + m).trim().replace(/ /g, '_'));
  }
  const urls = names => {
    const own = names.filter(Boolean).map(fileName);
    return [...own, ...own.filter(u => u.startsWith(folder)).map(u => u.slice(folder.length)).filter(n => BUNDLED_FILES.includes(n)).map(n => BUNDLED_FOLDER + n)];
  };
  return [...new Set([...urls(items), ...urls([DEFAULT_MODEL])])];
}

// ---------------------------------------------------------------------------
// 2. Device -> entities
// keys: translation keys of the integrations (Prusa Connect, PrusaLink, Bambu Lab, Moonraker, OctoPrint)
// fallback: search in the entity id, for integrations that use none of these keys
// ---------------------------------------------------------------------------
const isTemperature = s => s?.attributes.device_class === 'temperature';
const isPercent = s => s?.attributes.unit_of_measurement === '%';
const isDuration = s => s?.attributes.device_class === 'duration';
const isTimestamp = s => s?.attributes.device_class === 'timestamp';
const TARGET_WORDS = /target|ziel|soll/;

export const ROLES = {
  status: { keys: ['print_status', 'print_state', 'printer_state', 'state', 'status'],
    fallback: id => /(^|_)(print|printer|current|job|druck|drucker)_?(state|status)$/.test(id) || /_(state|status)$/.test(id) },
  progress: { keys: ['print_progress', 'progress'],
    fallback: (id, s) => isPercent(s) && /progress|percentage|fortschritt/.test(id) && !/download|feeder/.test(id) },
  nozzle: { multiple: true, keys: ['nozzle_temp', 'nozzle_temperature', 'left_nozzle_temp', 'right_nozzle_temp', 'heater_temperature'],
    accept: id => !/bed|bett|chamber/.test(id),
    fallback: (id, s) => isTemperature(s) && /nozzle|hotend|extruder|tool_?\d|duese/.test(id) && !TARGET_WORDS.test(id) },
  nozzle_target: { multiple: true, domains: ['sensor', 'number'],
    keys: ['target_nozzle_temp', 'nozzle_target_temperature', 'left_target_nozzle_temp', 'right_target_nozzle_temp', 'named_target'],
    accept: id => !/fan|luefter|bed|chamber/.test(id),
    fallback: (id, s) => isTemperature(s) && /nozzle|hotend|extruder|tool_?\d|duese/.test(id) && TARGET_WORDS.test(id) },
  bed: { keys: ['bed_temp', 'bed_temperature', 'heatbed_temperature'],
    fallback: (id, s) => isTemperature(s) && /bed|bett/.test(id) && !TARGET_WORDS.test(id) },
  bed_target: { domains: ['sensor', 'number'],
    keys: ['target_bed_temp', 'bed_target_temperature', 'heatbed_target_temperature', 'bed_target'],
    fallback: (id, s) => isTemperature(s) && /bed|bett/.test(id) && TARGET_WORDS.test(id) },
  remaining: { keys: ['remaining_time', 'time_remaining', 'print_time_left', 'slicer_print_time_left_estimate'],
    fallback: (id, s) => isDuration(s) && /remaining|time_left|restzeit|verbleibend/.test(id) },
  finish: { keys: ['finish_time', 'end_time', 'print_finish', 'print_eta'],
    fallback: (id, s) => isTimestamp(s) && /finish|end_time|eta$|fertig/.test(id) },
  file: { keys: ['subtask_name', 'job_name', 'filename', 'file_name', 'gcode_file'],
    fallback: id => /(file_?name|job_name|current_file|dateiname)$/.test(id) },
  layer: { keys: ['current_layer'], fallback: id => /current_layer|aktuelle_schicht/.test(id) },
  layers: { keys: ['total_layers', 'total_layer'], fallback: id => /total_layer|layer_count/.test(id) },
  pause: { domains: ['button'], keys: ['pause', 'pause_job', 'pause_print'],
    fallback: id => /(^|_)pause(_(print|job|druck))?$/.test(id) },
  resume: { domains: ['button'], keys: ['resume', 'resume_job', 'resume_print'],
    fallback: id => /(^|_)resume(_(print|job|druck))?$/.test(id) },
  stop: { domains: ['button'], keys: ['stop', 'cancel_job', 'cancel_print'],
    fallback: id => /(^|_)(stop|cancel|abort)_(print|job|druck)$/.test(id) },
  pos_x: { keys: ['axis_x', 'x_position', 'toolhead_position_x'], fallback: id => /(^|_)(x_position|position_x|axis_x|pos_x|x_pos|x_achse)$/.test(id) },
  pos_y: { keys: ['axis_y', 'y_position', 'toolhead_position_y'], fallback: id => /(^|_)(y_position|position_y|axis_y|pos_y|y_pos|y_achse)$/.test(id) },
  pos_z: { keys: ['axis_z', 'z_height', 'z_position', 'toolhead_position_z'], fallback: id => /(^|_)(z_position|position_z|axis_z|pos_z|z_pos|z_height|z_achse)$/.test(id) },
  camera: { domains: ['camera', 'image'], keys: ['camera', 'p1p_camera'],
    fallback: id => id.startsWith('camera.') && !/thumbnail|vorschau/.test(id) },
};

/** All entities of a device from hass.entities */
const isPrintFileInfo = e => /^(print_file|slicer_link|save_to_storage)$/.test(e.translation_key);   // what the integration says about the print file is no printer value
export const deviceEntities = (hass, deviceId) =>
  Object.values(hass?.entities || {}).filter(e => e.device_id === deviceId && !isPrintFileInfo(e));

/** Maps entities to roles. Returns { status: 'sensor.…', nozzle: ['sensor.…'], … } */
export function findEntities(hass, deviceId, overrides = {}, items = deviceEntities(hass, deviceId)) {
  const roles = {};
  for (const [role, r] of Object.entries(ROLES)) {
    let ids = [];
    if (overrides[role]) ids = [overrides[role]];
    else {
      const domains = r.domains || ['sensor'];
      const candidates = items.filter(e => domains.includes(e.entity_id.split('.')[0]) && (!r.accept || r.accept(e.entity_id)));
      for (const domain of domains) {
        for (const key of r.keys) {
          ids.push(...candidates.filter(e => e.translation_key === key && e.entity_id.startsWith(domain + '.')).map(e => e.entity_id));
        }
        if (ids.length) break;
      }
      if (!ids.length) ids = candidates.filter(e => r.fallback(e.entity_id, hass.states[e.entity_id])).map(e => e.entity_id);
    }
    if (ids.length) roles[role] = r.multiple ? ids : ids[0];
  }
  return roles;
}

/** A device counts as a printer when it has a state, and a progress or a nozzle temperature */
export function isPrinter(hass, deviceId, items) {
  const r = findEntities(hass, deviceId, {}, items);
  return !!r.status && !!(r.progress || r.nozzle);
}
export function findPrinters(hass) {
  const byDevice = new Map();
  for (const e of Object.values(hass?.entities || {})) {
    if (!e.device_id || isPrintFileInfo(e)) continue;
    if (!byDevice.has(e.device_id)) byDevice.set(e.device_id, []);
    byDevice.get(e.device_id).push(e);
  }
  return [...byDevice].filter(([id, l]) => hass.devices?.[id] && isPrinter(hass, id, l)).map(([id]) => id);
}

// ---------------------------------------------------------------------------
// 3. States and values
// ---------------------------------------------------------------------------
const STATE_GROUPS = {
  printing: ['printing', 'running', 'printing_sd', 'printing_streaming', 'resuming'],
  preparing: ['prepare', 'preparing', 'slicing', 'starting', 'starting_sd', 'starting_streaming', 'transferring_file', 'busy', 'init'],
  paused: ['paused', 'pause', 'pausing'],
  finished: ['finished', 'finish', 'complete', 'completed', 'finishing'],
  stopped: ['stopped', 'cancelled', 'canceled', 'cancelling'],
  error: ['error', 'failed', 'fault'],
  needs_attention: ['attention'],
  idle: ['idle', 'ready', 'standby', 'operational'],
  offline: ['offline', 'unavailable', 'unknown', 'offline_after_error', 'closed', 'connecting', 'open_serial', 'detect_serial'],
};
export function stateOf(stateObj) {
  if (!stateObj) return 'offline';
  const s = stateObj.state.toLowerCase();
  return Object.keys(STATE_GROUPS).find(k => STATE_GROUPS[k].includes(s)) || 'other';
}

export const toNumber = stateObj => {
  const n = stateObj && stateObj.state !== '' ? Number(stateObj.state) : NaN;
  return Number.isFinite(n) ? n : null;
};

/** Time remaining in minutes, if need be from the finish time */
export function remainingMinutes(leftover, finished, now = Date.now()) {
  const n = toNumber(leftover);
  if (n !== null) {
    const factor = { s: 1 / 60, min: 1, h: 60, d: 1440 }[leftover.attributes.unit_of_measurement] ?? 1;
    return Math.max(0, n * factor);
  }
  const t = finished ? Date.parse(finished.state) : NaN;
  return Number.isFinite(t) ? Math.max(0, (t - now) / 60000) : null;
}
export function durationText(min) {
  if (min === null) return '–';
  const m = Math.round(min);
  return m < 60 ? m + ' min' : Math.floor(m / 60) + ' h ' + String(m % 60).padStart(2, '0') + ' min';
}

const toolNumber = id => id.match(/(?:tool|werkzeug|extruder|nozzle)_?(\d+)/)?.[1] ?? id.match(/left|right/)?.[0] ?? '';

/**
 * The nozzle to show: { id, tool }. tool is set only on printers with several tools (1 to 5).
 * When the printer reports active tools the active one counts, and tool 1 when none is.
 * Without such sensors it is the hottest nozzle, and the first one when all are cold.
 */
export function activeNozzle(hass, ids = [], toolSensors = []) {
  if (toolSensors.length) {
    const nr = (toolSensors.find(k => hass.states[k.id]?.state === 'on') || { nr: 1 }).nr;
    const id = ids.find(i => toolNumber(i) === String(nr));
    if (id) return { id, tool: toolSensors.length > 1 ? nr : null };
  }
  let best = ids[0], max = 50;
  for (const id of ids) {
    const t = toNumber(hass.states[id]);
    if (t !== null && t > max) { max = t; best = id; }
  }
  return { id: best, tool: null };
}
export function targetOfNozzle(nozzleId, targets = []) {
  if (!nozzleId) return undefined;
  return targets.find(z => toolNumber(z) === toolNumber(nozzleId)) ?? (targets.length === 1 ? targets[0] : undefined);
}

/** Print area [width, depth] in mm: from the printer's attributes, otherwise by model */
export function printArea(info, registryEntries, stateObj) {
  const a = stateObj?.attributes || {}, x = Number(a.build_volume_x), y = Number(a.build_volume_y);
  if (x > 50 && y > 50) return [x, y];
  const fileName = recogniseModel(info, registryEntries?.[0]?.platform)?.fileName || '';
  return { prusa_xl: [360, 360], prusa_core_one: [250, 220], prusa_core_one_l: [300, 300], prusa_mini: [180, 180], bambu_lab_a1_mini: [180, 180],
    creality_k1: [220, 220], creality_ender_3: [220, 220], creality_k1_max: [300, 300], creality_k2_plus: [350, 350] }[fileName]
    || (/^prusa_mk/.test(fileName) ? [250, 210] : [250, 250]);
}

/** All tools with material, temperature and target, only when there are several: [{ nr, isActive, material, actual, target }] (entity ids) */
export function toolList(hass, items, toolSensors, roles) {
  if (toolSensors.length < 2) return [];
  const material = items.filter(e => e.entity_id.startsWith('sensor.') && (e.translation_key ? e.translation_key === 'material' : /_material$/.test(e.entity_id))).map(e => e.entity_id);
  const findFor = (ids, nr) => [ids].flat().find(i => i && toolNumber(i) === String(nr));
  return toolSensors.map(({ id, nr }) => ({ nr, id, isActive: hass.states[id]?.state === 'on', material: findFor(material, nr), actual: findFor(roles.nozzle, nr), target: findFor(roles.nozzle_target, nr) }));
}

export const PRINT_FOLDER = '/local/print_files/';
/** Addresses the print file may be at */
export function printFileUrls(config, name, platform) {
  let folder = (config.print_dir || PRINT_FOLDER).trim();
  if (!folder.endsWith('/')) folder += '/';
  const fileName = String(name || '').split(/[\\/]/).pop();
  if (!fileName) return [];
  const names = /\.(bgcode|gcode|bgc|gco|g)$/i.test(fileName) ? [fileName] : [fileName + '.bgcode', fileName + '.gcode'];
  const items = names.map(n => folder + encodeURIComponent(n));
  const query = `${config.device_id}?name=${encodeURIComponent(fileName)}`;
  // The Prusa Connect integration fetches the file from its server
  if (platform === 'prusa_connect' && config.device_id) items.unshift('/api/prusa_connect/print_file/' + query);
  return items;
}

/** Number of the tool that is picked up, or null */
export const activeTool = (hass, toolSensors) => toolSensors.find(k => hass.states[k.id]?.state === 'on')?.nr ?? null;

/** Position in mm, null for axes without a value */
export const position = (hass, roles) => Object.fromEntries(['x', 'y', 'z'].map(a => [a, toNumber(hass.states[roles['pos_' + a]])]));
