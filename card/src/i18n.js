// Texts of the card and its editor. English is the fallback for every other language.
const en = {
  target: 'Target {value}', heater_off: 'Heater off',
  device_gone: 'This device no longer exists in Home Assistant. Pick the printer again in the card editor.',
  choose_printer: 'Pick a printer in the card editor.',
  part_simplified: 'Simplified part.', nozzle: 'Nozzle', bed: 'Bed', remaining: 'Time left', layer: 'Layer', of: 'of {n}',
  z_height: 'Z height', from_file: 'from print file', no_print: 'No active print', progress: 'Progress', done_at: 'done {time}',
  tool: 'Tool', empty: 'empty', active: 'active',
  camera: 'Camera', pause: 'Pause', resume: 'Resume', stop: 'Stop',
  stop_print: 'Stop print', stop_question: 'Really stop the print?', keep_printing: 'Keep printing', yes_stop: 'Yes, stop',
  no_webgl: 'This device cannot show 3D content (WebGL is missing).', loading: 'Loading 3D model …',
  no_model: 'No 3D model found. {url} is missing.', broken_model: '{url} could not be read.', model_label: '3D model of the printer',
  'file.missing': 'The print file is missing.',
  'file.not_stored': 'The print file is not on the Prusa Connect server (turn on “Save to storage”).',
  'file.server': 'The Prusa Connect server does not hand out the print file.',
  'file.disabled': 'Fetching print files is turned off in the Prusa Connect integration.',
  'state.printing': 'Printing', 'state.preparing': 'Preparing', 'state.paused': 'Paused', 'state.finished': 'Finished', 'state.stopped': 'Stopped',
  'state.error': 'Error', 'state.needs_attention': 'Attention', 'state.idle': 'Ready', 'state.offline': 'Offline',
  'role.status': 'Print status', 'role.progress': 'Progress', 'role.nozzle': 'Nozzle temperature', 'role.nozzle_target': 'Nozzle target temperature',
  'role.bed': 'Bed temperature', 'role.bed_target': 'Bed target temperature', 'role.remaining': 'Time left', 'role.finish': 'Finish time',
  'role.file': 'File name', 'role.layer': 'Current layer', 'role.layers': 'Total layers', 'role.pause': 'Pause', 'role.resume': 'Resume', 'role.stop': 'Stop',
  'role.pos_x': 'X position', 'role.pos_y': 'Y position', 'role.pos_z': 'Z position', 'role.camera': 'Camera',
  'field.device_id': 'Printer', 'field._all': 'Offer all devices', 'field.name': 'Name', 'field.camera': 'Camera',
  'field.large_text': 'Large text on wide cards', 'field.model': '3D model', 'field.model_file': 'File name (overrides the detection)',
  'field.model_dir': 'Folder', 'field.height': 'Height of the 3D view', 'field.rotation': 'Rotation', 'field.z_up': 'Model lies on its back (Z axis up)',
  'field.auto_rotate': 'Rotate slowly', 'field.show_part': 'Show the part while printing', 'field.print_dir': 'Folder of the print files',
  'field.motion': 'Live motion (X, Y, Z)', 'field.enabled': 'Move head and bed', 'field.kinematics': 'Kinematics', 'field.scale': 'Scale (model units per mm)',
  'field.invert_x': 'Invert X', 'field.invert_y': 'Invert Y', 'field.invert_z': 'Invert Z',
  'field.offset_x': 'Origin X', 'field.offset_y': 'Origin Y', 'field.offset_z': 'Origin Z',
  'field.node_head': 'Node of the print head', 'field.node_gantry': 'Node of the gantry', 'field.node_bed': 'Node of the bed',
  'field.entities': 'Pick entities one by one',
  'help._all': 'Only needed when your printer is missing above', 'help.name': 'Empty: name of the device',
  'help.camera': 'Empty: camera of the device. Any camera in Home Assistant works',
  'help.model_file': 'For example my_printer.glb or /local/my_printer.glb. Works for any printer',
  'help.model_dir': 'Folder for your own models. They win over the bundled ones',
  'help.print_dir': 'With the print file in this folder the card shows the real part',
  'help.kinematics': 'Empty: automatic', 'help.scale': 'Empty: automatic. 0.001 for metres, 1 for millimetres',
  'help.node_head': 'Empty: Head_X, Printhead …', 'help.node_gantry': 'Empty: Gantry_Y, Z_Gantry …', 'help.node_bed': 'Empty: Bed_Z, Bed_Y …',
  corexy: 'CoreXY (bed moves in Z)', bedslinger: 'Bed slinger (bed moves in Y)', gantry: 'Moving gantry (bed stands still)',
  recognised: 'Recognised:', tools: '{n} tools', model: 'Model:', none_found: 'none found',
  put_model: 'For a matching model put a file at {url}', not_found: 'Not found:', all_found: 'All important values found',
  no_motion: 'No live position for {axes}. Without it the card moves from the print file.',
};
const de = {
  target: 'Ziel {value}', heater_off: 'Heizung aus',
  device_gone: 'Dieses Gerät gibt es in Home Assistant nicht mehr. Wähle den Drucker im Karteneditor neu aus.',
  choose_printer: 'Wähle im Karteneditor einen Drucker aus.',
  part_simplified: 'Bauteil vereinfacht.', nozzle: 'Düse', bed: 'Bett', remaining: 'Restzeit', layer: 'Schicht', of: 'von {n}',
  z_height: 'Z-Höhe', from_file: 'laut Druckdatei', no_print: 'Kein aktiver Druck', progress: 'Fortschritt', done_at: 'fertig {time}',
  tool: 'Werkzeug', empty: 'leer', active: 'aktiv',
  camera: 'Kamera', pause: 'Pause', resume: 'Fortsetzen', stop: 'Stopp',
  stop_print: 'Druck stoppen', stop_question: 'Druck wirklich stoppen?', keep_printing: 'Weiterdrucken', yes_stop: 'Ja, stoppen',
  no_webgl: 'Dieses Gerät kann keine 3D-Inhalte anzeigen (WebGL fehlt).', loading: '3D-Modell wird geladen …',
  no_model: 'Kein 3D-Modell gefunden. Es fehlt {url}.', broken_model: '{url} konnte nicht gelesen werden.', model_label: '3D-Modell des Druckers',
  'file.missing': 'Die Druckdatei fehlt.',
  'file.not_stored': 'Die Druckdatei liegt nicht auf dem Prusa-Connect-Server („Auf Speicher sichern“ einschalten).',
  'file.server': 'Der Prusa-Connect-Server gibt die Druckdatei nicht heraus.',
  'file.disabled': 'Das Abrufen der Druckdateien ist in der Integration Prusa Connect ausgeschaltet.',
  'state.printing': 'Druckt', 'state.preparing': 'Bereitet vor', 'state.paused': 'Pausiert', 'state.finished': 'Fertig', 'state.stopped': 'Gestoppt',
  'state.error': 'Fehler', 'state.needs_attention': 'Achtung', 'state.idle': 'Bereit', 'state.offline': 'Offline',
  'role.status': 'Druckstatus', 'role.progress': 'Fortschritt', 'role.nozzle': 'Düsentemperatur', 'role.nozzle_target': 'Düse Zieltemperatur',
  'role.bed': 'Betttemperatur', 'role.bed_target': 'Bett Zieltemperatur', 'role.remaining': 'Restzeit', 'role.finish': 'Fertig um',
  'role.file': 'Dateiname', 'role.layer': 'Aktuelle Schicht', 'role.layers': 'Schichten gesamt', 'role.pause': 'Pause', 'role.resume': 'Fortsetzen', 'role.stop': 'Stopp',
  'role.pos_x': 'X-Position', 'role.pos_y': 'Y-Position', 'role.pos_z': 'Z-Position', 'role.camera': 'Kamera',
  'field.device_id': 'Drucker', 'field._all': 'Alle Geräte zur Auswahl anzeigen', 'field.name': 'Name', 'field.camera': 'Kamera',
  'field.large_text': 'Große Schrift auf breiten Karten', 'field.model': '3D-Modell', 'field.model_file': 'Dateiname (überschreibt die Erkennung)',
  'field.model_dir': 'Ordner', 'field.height': 'Höhe der 3D-Ansicht', 'field.rotation': 'Drehung', 'field.z_up': 'Modell liegt auf dem Rücken (Z-Achse oben)',
  'field.auto_rotate': 'Langsam drehen', 'field.show_part': 'Bauteil während des Drucks anzeigen', 'field.print_dir': 'Ordner der Druckdateien',
  'field.motion': 'Live-Bewegung (X, Y, Z)', 'field.enabled': 'Kopf und Bett live bewegen', 'field.kinematics': 'Bauart', 'field.scale': 'Skalierung (Modelleinheiten pro mm)',
  'field.invert_x': 'X umkehren', 'field.invert_y': 'Y umkehren', 'field.invert_z': 'Z umkehren',
  'field.offset_x': 'Nullpunkt X', 'field.offset_y': 'Nullpunkt Y', 'field.offset_z': 'Nullpunkt Z',
  'field.node_head': 'Knoten Druckkopf', 'field.node_gantry': 'Knoten Portal', 'field.node_bed': 'Knoten Bett',
  'field.entities': 'Entitäten einzeln festlegen',
  'help._all': 'Nur nötig, wenn dein Drucker oben fehlt', 'help.name': 'Leer: Name des Geräts',
  'help.camera': 'Leer: Kamera des Geräts. Jede Kamera aus Home Assistant geht',
  'help.model_file': 'Zum Beispiel mein_drucker.glb oder /local/mein_drucker.glb. Geht für jeden Drucker',
  'help.model_dir': 'Ordner für eigene Modelle. Sie gehen den mitgelieferten vor',
  'help.print_dir': 'Mit der Druckdatei in diesem Ordner zeigt die Karte das echte Bauteil',
  'help.kinematics': 'Leer: automatisch', 'help.scale': 'Leer: automatisch. In Metern 0,001, in Millimetern 1',
  'help.node_head': 'Leer: Head_X, Printhead …', 'help.node_gantry': 'Leer: Gantry_Y, Z_Gantry …', 'help.node_bed': 'Leer: Bed_Z, Bed_Y …',
  corexy: 'CoreXY (Bett fährt in Z)', bedslinger: 'Bettschubser (Bett fährt in Y)', gantry: 'Fahrendes Portal (Bett steht)',
  recognised: 'Erkannt:', tools: '{n} Werkzeuge', model: 'Modell:', none_found: 'keines gefunden',
  put_model: 'Für ein passendes Modell lege eine Datei unter {url} ab', not_found: 'Nicht gefunden:', all_found: 'Alle wichtigen Werte gefunden',
  no_motion: 'Keine Live-Position für {axes}. Ohne sie bewegt sich die Karte nach der Druckdatei.',
};
export const LANGUAGES = { en, de };

let texts = en;
/** Takes over the language of the user's profile */
export function setLanguage(hass) {
  const language = hass?.locale?.language || hass?.language || 'en';
  texts = LANGUAGES[language.split('-')[0]] || en;
}

/** The text of a key. vars fills the {placeholders}, fallback is returned for unknown keys. */
export function t(key, vars, fallback = key) {
  const text = texts[key] ?? en[key];
  if (text === undefined) return fallback;
  return vars ? text.replace(/\{(\w+)\}/g, (_, name) => vars[name] ?? '') : text;
}
