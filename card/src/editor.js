// Visual editor: ha-form with Home Assistant's own device picker
import { LitElement, html, css, nothing } from 'lit';
import { DEFAULT_MODEL, ROLES, MODEL_FOLDER, PRINT_FOLDER, deviceInfo, deviceEntities, findEntities, findPrinters, modelUrls, findTools } from './printers.js';
import { t, setLanguage } from './i18n.js';

// Home Assistant loads ha-form only when needed. The button card's editor brings it along.
async function loadHaForm() {
  if (customElements.get('ha-form')) return;
  const helpers = await window.loadCardHelpers?.();
  helpers?.createCardElement({ type: 'button' });
  await customElements.whenDefined('hui-button-card');
  await customElements.get('hui-button-card').getConfigElement?.();
}

export class PrinterCardEditor extends LitElement {
  static properties = {
    hass: { attribute: false }, lovelace: { attribute: false },
    _config: { state: true }, _all: { state: true }, _check: { state: true },
  };
  static styles = css`
    .recognised { margin-top: 16px; padding: 12px 16px; border-radius: 8px; border: 1px solid var(--divider-color); line-height: 1.5; overflow-wrap: anywhere; }
    .missing { color: var(--warning-color, #b26a00); }
  `;

  setConfig(config) { this._config = config; }
  connectedCallback() {
    super.connectedCallback();
    loadHaForm().catch(e => console.error('prusa-connect-printer-card: ha-form is missing', e));
  }

  _schema() {
    const h = this.hass;
    if (this._printersFor !== h.entities) { this._printersFor = h.entities; this._printers = findPrinters(h); }
    // Offer only printers. The chosen one always stays visible.
    const ids = [...new Set([...this._printers, this._config.device_id])].filter(id => h.devices?.[id]);
    const filter = ids.map(id => {
      const d = h.devices[id], f = {};
      if (d.manufacturer) f.manufacturer = d.manufacturer;
      if (d.model) f.model = d.model;
      if (!d.model) f.integration = deviceEntities(h, id)[0]?.platform;
      return f;
    }).filter(f => Object.values(f).some(Boolean));
    const everything = this._all || !this._printers.length;
    return [
      { name: 'device_id', required: true, selector: { device: everything ? {} : { filter } } },
      { name: '_all', selector: { boolean: {} } },
      { name: 'name', selector: { text: {} } },
      { name: 'camera', selector: { entity: { filter: { domain: ['camera', 'image'] } } } },
      { name: 'large_text', selector: { boolean: {} } },
      { type: 'expandable', name: 'model', flatten: true, title: t('field.model'), icon: 'mdi:cube-outline', schema: [
        { name: 'model_file', selector: { text: {} } },
        { name: 'model_dir', selector: { text: {} } },
        { name: 'height', selector: { number: { min: 200, max: 900, step: 10, mode: 'slider', unit_of_measurement: 'px' } } },
        { name: 'rotation', selector: { number: { min: -180, max: 180, step: 15, mode: 'slider', unit_of_measurement: '°' } } },
        { name: 'z_up', selector: { boolean: {} } },
        { name: 'auto_rotate', selector: { boolean: {} } },
        { name: 'show_part', selector: { boolean: {} } },
        { name: 'print_dir', selector: { text: {} } },
      ] },
      { type: 'expandable', name: 'motion', title: t('field.motion'), icon: 'mdi:axis-arrow', schema: [
        { name: 'enabled', selector: { boolean: {} } },
        { name: 'kinematics', selector: { select: { mode: 'dropdown', options: [
          { value: 'corexy', label: t('corexy') }, { value: 'bedslinger', label: t('bedslinger') }, { value: 'gantry', label: t('gantry') }] } } },
        { name: 'scale', selector: { number: { min: 0, step: 'any', mode: 'box' } } },
        ...['x', 'y', 'z'].map(a => ({ name: 'invert_' + a, selector: { boolean: {} } })),
        ...['x', 'y', 'z'].map(a => ({ name: 'offset_' + a, selector: { number: { min: -1000, max: 1000, step: 1, mode: 'box', unit_of_measurement: 'mm' } } })),
        ...['node_head', 'node_gantry', 'node_bed'].map(name => ({ name, selector: { text: {} } })),
      ] },
      { type: 'expandable', name: 'entities', title: t('field.entities'), icon: 'mdi:format-list-bulleted', schema:
        Object.entries(ROLES).filter(([r]) => r !== 'camera').map(([name, r]) => ({ name, selector: { entity: { filter: { domain: r.domains || ['sensor'] } } } })) },
    ];
  }

  willUpdate() {
    if (!this.hass || !this._config) return;
    setLanguage(this.hass);
    const id = this._config.device_id, info = deviceInfo(this.hass, id);
    const urls = info ? modelUrls(this._config, info, deviceEntities(this.hass, id)) : [];
    const key = urls.join('|');
    if (key === this._checkedFor) return;
    this._checkedFor = key; this._check = null;
    if (urls.length) Promise.all(urls.map(async url => {
      try { return { url, found: (await fetch(url, { method: 'HEAD', cache: 'no-cache' })).ok }; } catch { return { url, found: false }; }
    })).then(p => { if (this._checkedFor === key) this._check = p; });
  }

  render() {
    if (!this.hass || !this._config) return nothing;
    return html`
      <ha-form
        .hass=${this.hass}
        .data=${{ height: 420, rotation: 0, model_dir: MODEL_FOLDER, show_part: true, print_dir: PRINT_FOLDER, ...this._config, motion: { enabled: true, ...this._config.motion }, _all: !!this._all }}
        .schema=${this._schema()}
        .computeLabel=${f => t('field.' + f.name, null, null) || t('role.' + f.name, null, null) || f.name}
        .computeHelper=${f => t('help.' + f.name, null, null) || undefined}
        @value-changed=${this._changed}
      ></ha-form>
      ${this._recognised()}`;
  }

  _recognised() {
    const id = this._config.device_id, info = deviceInfo(this.hass, id);
    if (!info) return nothing;
    const r = findEntities(this.hass, id, this._config.entities);
    const notFound = ['status', 'progress', 'nozzle', 'bed', 'remaining'].filter(k => !r[k] && !(k === 'remaining' && r.finish)).map(k => t('role.' + k));
    const missingAxes = this._config.motion?.enabled === false ? [] : ['x', 'y', 'z'].filter(a => !r['pos_' + a]).map(a => a.toUpperCase());
    const tools = findTools(deviceEntities(this.hass, id)).length;
    const p = this._check, chosen = p?.find(x => x.found);
    return html`<div class="recognised" role="status">
      <div><b>${t('recognised')}</b> ${[info.maker, info.model].filter(Boolean).join(' ') || info.name}${tools > 1 ? ', ' + t('tools', { n: tools }) : ''}</div>
      ${p ? html`<div><b>${t('model')}</b> ${chosen ? chosen.url : t('none_found')}</div>
        ${chosen && !chosen.url.endsWith(DEFAULT_MODEL) ? nothing : html`<div class="missing">${t('put_model', { url: p[0].url })}</div>`}` : nothing}
      ${notFound.length ? html`<div class="missing">${t('not_found')} ${notFound.join(', ')}</div>` : html`<div>${t('all_found')}</div>`}
      ${missingAxes.length ? html`<div>${t('no_motion', { axes: missingAxes.join(', ') })}</div>` : nothing}
    </div>`;
  }

  _changed(e) {
    e.stopPropagation();
    const { _all, ...next } = e.detail.value;
    this._all = _all;
    // Empty fields and defaults do not belong in the YAML
    const entities = Object.fromEntries(Object.entries(next.entities || {}).filter(([, v]) => v));
    next.entities = Object.keys(entities).length ? entities : undefined;
    const motion = Object.fromEntries(Object.entries(next.motion || {}).filter(([k, v]) => (k === 'enabled' ? v === false : v)));
    next.motion = Object.keys(motion).length ? motion : undefined;
    if (next.height === 420) delete next.height;
    if (next.model_dir === MODEL_FOLDER) delete next.model_dir;
    if (next.print_dir === PRINT_FOLDER) delete next.print_dir;
    if (next.show_part !== false) delete next.show_part;
    for (const k of Object.keys(next)) if (k === 'show_part') continue; else if (next[k] === undefined || next[k] === '' || next[k] === null || next[k] === false || (k === 'rotation' && !next[k])) delete next[k];
    if (JSON.stringify(next) === JSON.stringify(this._config)) return;
    this._config = next;
    this.dispatchEvent(new CustomEvent('config-changed', { detail: { config: next }, bubbles: true, composed: true }));
  }
}
