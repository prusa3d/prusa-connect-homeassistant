// 3D printer card for Home Assistant
import { LitElement, html, css, nothing } from 'lit';
import { Viewer } from './viewer.js';
import { PrinterCardEditor } from './editor.js';
import {
  deviceInfo, deviceEntities, findEntities, findPrinters, isPrinter,
  modelUrls, stateOf, toNumber, remainingMinutes, durationText, activeNozzle, targetOfNozzle, findTools, motionType, activeTool, position, printArea, printFileUrls, toolList, 
} from './printers.js';
import { t, setLanguage } from './i18n.js';

const CARD_TYPE = 'prusa-connect-printer-card';
const COLORS = {
  printing: 'var(--primary-color)', preparing: 'var(--primary-color)', paused: 'var(--warning-color,#ffa600)', needs_attention: 'var(--warning-color,#ffa600)',
  error: 'var(--error-color,#db4437)', offline: 'var(--disabled-color,#888)',
};
// The states in which a button makes sense. For unknown states the integration decides.
const ALLOWED = {
  pause: ['printing', 'other'],
  resume: ['paused', 'other'],
  stop: ['printing', 'preparing', 'paused', 'needs_attention', 'other'],
};

class PrinterCard extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true }, _message: { state: true }, _asking: { state: true }, _locked: { state: true }, _waiting: { state: true }, _part: { state: true },
  };

  static getConfigElement() { return document.createElement(CARD_TYPE + '-editor'); }
  static getStubConfig(hass) {
    const id = findPrinters(hass)[0];
    return id ? { device_id: id } : {};
  }
  getCardSize() { return Math.ceil(((this._config?.height || 420) + 230) / 50); }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  setConfig(config) {
    if (config.device_id !== undefined && typeof config.device_id !== 'string') throw new Error('device_id must be a device id');
    if (config.device_id !== this._config?.device_id) { this._cancelStop(); this._jobName = ''; }
    this._config = config;
    this._rolesFor = null;
  }

  // Home Assistant reports every change in the house. Only this printer's values cause a new render.
  shouldUpdate(changed) {
    if (!this._config || !this.hass) return false;
    if (changed.size > 1 || !changed.has('hass')) return true;
    const old = changed.get('hass');
    return !old || old.entities !== this.hass.entities || old.devices !== this.hass.devices || old.locale !== this.hass.locale
      || this._ids.some(id => old.states[id] !== this.hass.states[id]);
  }

  willUpdate() {
    const h = this.hass, id = this._config.device_id;
    setLanguage(h);
    // The search also needs the units of hass.states, which may still be missing while Home Assistant starts
    const deviceEntries = this._rolesFor === h.entities ? this._device : deviceEntities(h, id);
    const found = deviceEntries.filter(e => h.states[e.entity_id]).length;
    if (this._rolesFor !== h.entities || found !== this._known) {
      this._rolesFor = h.entities; this._device = deviceEntries; this._known = found;
      this._roles = findEntities(h, id, this._config.entities, deviceEntries);
      if (this._config.camera) this._roles.camera = this._config.camera;
      this._ids = [...new Set([...deviceEntries.map(e => e.entity_id), ...Object.values(this._roles).flat()])];
    }
    this._info = deviceInfo(h, id);
    this._state = stateOf(this._st('status'));
    if (this._waiting && this._waiting.state !== this._state) this._waiting = null;
    if (this._asking && !this._may('stop')) this._cancelStop();
  }

  _st(role) { return this.hass.states[[this._roles[role]].flat()[0]]; }
  _value(stateObj) {
    if (!stateObj || ['unavailable', 'unknown', ''].includes(stateObj.state)) return '–';
    return this.hass.formatEntityState?.(stateObj) ?? [stateObj.state, stateObj.attributes.unit_of_measurement].filter(Boolean).join(' ');
  }
  _temp(stateObj) {
    const n = toNumber(stateObj);
    return n === null ? '–' : Math.round(n) + ' ' + (stateObj.attributes.unit_of_measurement || '°C');
  }
  _target(stateObj) {
    const n = toNumber(stateObj);
    return n === null ? '' : n > 0 ? t('target', { value: this._temp(stateObj) }) : t('heater_off');
  }

  render() {
    const c = this._config;
    if (!c.device_id || !this._info) {
      return html`<ha-card><div class="empty">${c.device_id
        ? t('device_gone') : t('choose_printer')}</div></ha-card>`;
    }
    const z = this._state, r = this._roles, h = this.hass;
    const isRunning = ['printing', 'preparing', 'paused', 'needs_attention', 'other'].includes(z);
    const percent = z === 'finished' ? 100 : isRunning ? toNumber(this._st('progress')) : null;
    const { id: nozzleId, tool } = activeNozzle(h, [r.nozzle].flat().filter(Boolean), c.entities?.nozzle ? [] : findTools(this._device));
    const target = targetOfNozzle(nozzleId, [r.nozzle_target].flat().filter(Boolean));
    const leftover = isRunning ? remainingMinutes(this._st('remaining'), this._st('finish')) : null;
    const finishState = isRunning ? this._st('finish') : null;
    const layerNo = isRunning ? toNumber(this._st('layer')) : null, layerTotal = toNumber(this._st('layers'));
    // Without a layer sensor the layer comes from the print file
    const own = isRunning && layerNo === null ? this._viewer?.layerNo() : null;
    // Without a Z sensor the layer height of the print file is shown, and labelled so: it is no measurement
    const fileHeight = isRunning && !r.pos_z ? this._viewer?.layerNo()?.z ?? null : null;
    const zHeight = fileHeight ?? toNumber(this._st('pos_z'));
    const fileState = this._st('file');
    const text = z === 'other' ? this._value(this._st('status')) : t('state.' + z);
    const accent = COLORS[z] || 'var(--success-color,#43a047)';
    const large = (this._large = !!c.large_text);
    const pct = percent === null ? null : Math.min(100, Math.max(0, percent));

    return html`<ha-card class=${large ? 'large' : ''} style="--accent:${accent}">
      <div class="header"><span>${c.name || this._info.name}</span><i role="img" aria-label=${text}></i></div>
      <div class="stage" style="height:${Number(c.height) || 420}px">
        ${this._message ? html`<div class="notice">${this._message}</div>` : this._part === 'block' ? html`<div class="notice compact">${t('part_simplified')} ${this._reason()}</div>` : nothing}
      </div>
      <div class="values">
        <div>
          ${this._box(tool ? t('nozzle') + ' T' + tool : t('nozzle'), nozzleId, this._temp(h.states[nozzleId]), this._target(h.states[target]))}
          ${this._box(t('bed'), r.bed, this._temp(this._st('bed')), this._target(this._st('bed_target')))}
        </div>
        <div>
          ${this._box(t('remaining'), r.remaining || r.finish, durationText(leftover), this._clock(finishState))}
          ${this._box(t('layer'), r.layer || (own && r.progress), own ? String(own.nr) : layerNo === null ? '–' : String(layerNo), own ? t('of', { n: own.from }) : layerNo !== null && layerTotal ? t('of', { n: layerTotal }) : '')}
          ${this._box(t('z_height'), r.pos_z || (fileHeight !== null && r.progress), zHeight === null ? '–' : zHeight.toLocaleString(h.locale?.language || 'en', { minimumFractionDigits: 1, maximumFractionDigits: 2 }) + ' mm', fileHeight === null ? '' : t('from_file'))}
        </div>
      </div>
      ${this._toolBar()}
      <div class="status">
        <button class="line" ?disabled=${!r.status} @click=${() => this._moreInfo(r.status)}>
          <b>${text}</b>${isRunning && pct !== null ? html`<b>${Math.round(pct)} %</b>` : nothing}
        </button>
        <div class="file">${isRunning && this._value(fileState) !== '–' ? this._value(fileState) : isRunning ? '' : t('no_print')}</div>
        <div class="bar" role="progressbar" aria-label=${t('progress')} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${pct === null ? nothing : Math.round(pct)}><i style="width:${pct ?? 0}%"></i></div>
        ${this._asking ? this._stopQuestion() : this._buttons()}
      </div>
    </ha-card>`;
  }

  _clock(stateObj) {
    const d = stateObj ? new Date(stateObj.state) : null;
    if (!d || isNaN(d)) return '';
    const l = this.hass.locale?.language || 'en', today = d.toDateString() === new Date().toDateString();
    return t('done_at', { time: d.toLocaleString(l, { ...(today ? {} : { weekday: 'short' }), hour: '2-digit', minute: '2-digit' }) });
  }
  _box(title, id, text, note) {
    if (!id) return nothing;
    return html`<button class="box" @click=${() => this._moreInfo(id)}><span>${title}</span><b>${text}</b>${note ? html`<small>${note}</small>` : nothing}</button>`;
  }
  // Printers with several tools: every tool with its material and temperature, the picked one is outlined
  _toolBar() {
    const everything = toolList(this.hass, this._device, findTools(this._device), this._roles);
    if (!everything.length) return nothing;
    return html`<ul class="tools">${everything.map(w => {
      const material = this._value(this.hass.states[w.material]), actual = this._temp(this.hass.states[w.actual]), target = this._target(this.hass.states[w.target]);
      return html`<li><button class=${w.isActive ? 'on' : ''} aria-label=${`${t('tool')} ${w.nr}, ${material === '–' ? t('empty') : material}, ${actual}${target ? ', ' + target : ''}${w.isActive ? ', ' + t('active') : ''}`}
        @click=${() => this._moreInfo(w.actual || w.id)}><span>T${w.nr} ${material === '–' ? t('empty') : material}</span><b>${actual}</b><small>${target}</small></button></li>`;
    })}</ul>`;
  }
  _buttons() {
    const r = this._roles, everything = [
      r.camera && html`<button @click=${() => this._moreInfo(r.camera)}>${t('camera')}</button>`,
      r.pause && html`<button ?disabled=${!this._may('pause')} @click=${() => this._press('pause')}>${t('pause')}</button>`,
      r.resume && html`<button ?disabled=${!this._may('resume')} @click=${() => this._press('resume')}>${t('resume')}</button>`,
      r.stop && html`<button ?disabled=${!this._may('stop')} @click=${this._askStop}>${t('stop')}</button>`,
    ].filter(Boolean);
    return everything.length ? html`<div class="buttons">${everything}</div>` : nothing;
  }
  _stopQuestion() {
    return html`<div class="ask" role="alertdialog" aria-label=${t('stop_print')}>
      <span>${t('stop_question')}</span>
      <div class="buttons"><button @click=${this._cancelStop}>${t('keep_printing')}</button>
      <button class="danger" ?disabled=${this._locked} @click=${() => { this._cancelStop(); this._press('stop'); }}>${t('yes_stop')}</button></div>
    </div>`;
  }

  _may(action) {
    const s = this._st(action);
    return !!s && s.state !== 'unavailable' && !this._waiting && ALLOWED[action].includes(this._state);
  }
  _askStop() {
    this._asking = true; this._locked = true;          // locked for a second against double taps
    clearTimeout(this._timer);
    this._timer = setTimeout(() => { this._locked = false; this._timer = setTimeout(() => this._cancelStop(), 14000); }, 1000);
  }
  _cancelStop() { clearTimeout(this._timer); this._asking = false; this._locked = false; }
  async _press(action) {
    if (!this._may(action)) return;
    // Buttons stay locked until the printer reports a new state, for ten seconds at most
    const waiting = (this._waiting = { state: this._state });
    const release = () => { if (this._waiting === waiting) this._waiting = null; };
    setTimeout(release, 10000);
    try { await this.hass.callService('button', 'press', { entity_id: this._roles[action] }); }
    catch (e) { console.error(CARD_TYPE, action, e); release(); } // Home Assistant shows the error itself
  }
  _moreInfo(entityId) {
    if (entityId) this.dispatchEvent(new CustomEvent('hass-more-info', { detail: { entityId }, bubbles: true, composed: true }));
  }

  // --- 3D view ------------------------------------------------------------
  updated() {
    const stage = this.renderRoot.querySelector('.stage');
    if (!this.isConnected || !stage) return this._dropViewer();
    if (this._viewer?.stage !== stage) {
      this._dropViewer();
      if (this._noWebgl) return;
      try { this._viewer = new Viewer(stage); }
      catch (e) { console.error(CARD_TYPE, e); this._noWebgl = true; this._message = t('no_webgl'); return; }
    }
    const c = this._config;
    this._viewer.sideMargin = this._large ? 1 : 0;
    if (this._rotating !== !!c.auto_rotate) this._viewer.rotating = this._rotating = !!c.auto_rotate;
    const urls = modelUrls(c, this._info, this._device);
    const cacheKey = JSON.stringify([urls, c.rotation, c.z_up]);
    const fallbackMotion = motionType(this._info, this._device), motion = JSON.stringify([fallbackMotion, c.motion]);
    this._viewer.position(position(this.hass, this._roles), activeTool(this.hass, findTools(this._device)));
    this._viewer.onPrintFile = () => this.requestUpdate('_config');
    this._part = this._viewer.setPrint(this._print());
    if (cacheKey !== this._loaded) { this._loaded = cacheKey; this._motion = motion; this._loadModel(urls, fallbackMotion); }
    else if (motion !== this._motion) { this._motion = motion; this._viewer.motion({ fallbackMotion, overrides: c.motion }); }
  }
  _reason() {
    if (this._device[0]?.platform !== 'prusa_connect') return t('file.missing');
    const reason = this._viewer?.reading?.reason;
    return t('file.' + (['not_stored', 'server', 'disabled'].includes(reason) ? reason : 'missing'));
  }
  _print() {
    const z = this._state, c = this._config, isRunning = z === 'printing';
    if (c.show_part === false || c.motion?.enabled === false || !['printing', 'paused', 'needs_attention', 'finished'].includes(z)) return null;
    const p = this._st('progress'), h = this._st('pos_z'), fileState = this._st('file'), name = this._value(fileState) === '–' ? '' : fileState.state;
    const since = s => (s ? Date.parse(s.last_changed) : null);
    const speedFactor = toNumber(this._device.map(e => e.entity_id).filter(id => id.startsWith('number.')).filter(id => this.hass.entities[id]?.translation_key === 'speed' || /print_speed$/.test(id)).map(id => this.hass.states[id])[0]);
    // Not every integration keeps the name after the print has ended
    if (name) this._jobName = name;
    const jobName = this._jobName || '';
    return { cacheKey: jobName, urls: printFileUrls(c, jobName, this._device[0]?.platform), fetcher: (...a) => this.hass.fetchWithAuth(...a), area: printArea(this._info, this._device, this._st('status')), isRunning, finished: z === 'finished',
      percent: toNumber(p) || 0, percentSince: since(p), z: toNumber(h), zSince: since(h), speedFactor: speedFactor > 0 ? speedFactor / 100 : 1 };
  }
  async _loadModel(urls, fallbackMotion) {
    const c = this._config, viewer = this._viewer;
    this._message = t('loading');
    const e = await viewer.load(urls, { turn: c.rotation, zUp: c.z_up, fallbackMotion, motion: c.motion });
    if (!e || this._viewer !== viewer) return;
    this.requestUpdate('_config');
    for (const f of e.errors) console.warn(`${CARD_TYPE}: ${f.url} not loaded (${f.reason})`);
    const broken = e.errors.find(f => !f.missing);
    this._message = !e.url ? t('no_model', { url: urls.at(-1) })
      : broken ? t('broken_model', { url: broken.url }) : '';
  }
  _dropViewer() { this._viewer?.dispose(); this._viewer = null; this._loaded = null; this._rotating = null; }
  connectedCallback() { super.connectedCallback(); if (this.hasUpdated) this.requestUpdate('_config'); }
  disconnectedCallback() { super.disconnectedCallback(); this._dropViewer(); this._cancelStop(); }

  static styles = css`
    :host { display: block; height: 100%; }
    ha-card { display: flex; flex-direction: column; height: 100%; box-sizing: border-box; position: relative; overflow: hidden; container-type: inline-size; color: var(--primary-text-color); }
    button { font: inherit; color: inherit; border: 0; background: none; padding: 0; cursor: pointer; }
    button:disabled { cursor: default; }
    button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    .header { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 16px 16px 4px; font-size: calc(20px * var(--g, 1)); }
    .header span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .header i { flex: none; width: 11px; height: 11px; border-radius: 50%; background: var(--accent); }
    .stage { position: relative; flex: 1 0 auto; }
    canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; outline: none; cursor: grab; }
    canvas:active { cursor: grabbing; }
    .notice { position: absolute; inset: auto 0 8px; padding: 0 24px; text-align: center; color: var(--secondary-text-color); pointer-events: none; overflow-wrap: anywhere; }
    .compact { font-size: 12px; }
    .values { display: flex; flex-wrap: wrap; gap: 8px; padding: 8px 16px 0; }
    .values > div { display: contents; }
    .box { flex: 1 1 calc(50% - 4px); box-sizing: border-box; display: flex; flex-direction: column; align-items: center; padding: 8px 12px; border: 1px solid var(--divider-color); border-radius: 8px;
      background: color-mix(in srgb, var(--ha-card-background, var(--card-background-color, #fff)) 82%, transparent); }
    .box span { font-size: calc(16px * var(--g, 1)); }
    .box b { font-size: calc(24px * var(--g, 1)); line-height: 1.3; white-space: nowrap; }
    .box small { font-size: calc(14px * var(--g, 1)); color: var(--secondary-text-color); white-space: nowrap; }
    .tools { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: 6px; margin: 8px 16px 0; padding: 0; list-style: none; }
    .tools button { width: 100%; height: 100%; box-sizing: border-box; padding: 6px 4px; border: 1px solid var(--divider-color); border-radius: 8px; font-variant-numeric: tabular-nums; }
    .tools button.on { border-color: var(--primary-color); box-shadow: inset 0 0 0 1px var(--primary-color); }
    .tools span, .tools small { display: block; font-size: calc(14px * var(--g, 1)); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .tools b { display: block; font-size: calc(18px * var(--g, 1)); white-space: nowrap; }
    .tools small { min-height: 1.4em; color: var(--secondary-text-color); }
    .status { padding: 12px 16px 16px; }
    .line { display: flex; justify-content: space-between; width: 100%; font-size: calc(28px * var(--g, 1)); line-height: 1.3; text-align: left; }
    .file { min-height: 1.5em; font-size: calc(18px * var(--g, 1)); line-height: 1.5; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .bar { height: 12px; margin: 8px 0 16px; border-radius: 6px; overflow: hidden; background: var(--divider-color); }
    .bar i { display: block; height: 100%; border-radius: 6px; background: var(--accent); transition: width .6s; }
    .buttons { display: grid; grid-template-columns: repeat(auto-fit, minmax(94px, 1fr)); gap: 8px; }
    .buttons button { min-height: 48px; padding: 0 4px; border-radius: 8px; font-size: calc(18px * var(--g, 1)); background: var(--secondary-background-color); }
    .buttons button:disabled { opacity: .45; }
    .buttons .danger { background: var(--error-color, #db4437); color: #fff; }
    .ask > span { display: block; margin-bottom: 8px; font-size: calc(18px * var(--g, 1)); }
    .empty { padding: 24px 16px; font-size: calc(18px * var(--g, 1)); }
    @container (max-width: 400px) { .buttons { grid-template-columns: 1fr 1fr; } }
    @container (max-width: 480px) { .tools { grid-auto-flow: row; grid-template-columns: repeat(auto-fit, minmax(92px, 1fr)); } }
    /* Large text grows with the card's width */
    @container (min-width: 700px) { .large > * { --g: 1.2; } }
    @container (min-width: 900px) { .large > * { --g: 1.4; } }
    @container (min-width: 1200px) { .large > * { --g: 1.6; } }
    /* Wide card: values sit left and right above the model */
    @container (min-width: 560px) {
      .values { position: absolute; inset: 60px 16px auto; padding: 0; justify-content: space-between; pointer-events: none; }
      .values > div { display: flex; flex-direction: column; gap: 16px; }
      .box { flex: none; min-width: 132px; pointer-events: auto; }
    }
  `;
}

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE + '-editor', PrinterCardEditor);
  customElements.define(CARD_TYPE, PrinterCard);
  (window.customCards ||= []).push({
    type: CARD_TYPE, name: '3D printer', description: 'Pick a printer and see it live in 3D. Comes with a CORE One model and takes your own model of any other printer.', preview: false,
    getEntitySuggestion: (hass, entityId) => {
      const id = hass.entities?.[entityId]?.device_id;
      return id && isPrinter(hass, id, deviceEntities(hass, id)) ? { config: { type: 'custom:' + CARD_TYPE, device_id: id } } : null;
    },
  });
}
