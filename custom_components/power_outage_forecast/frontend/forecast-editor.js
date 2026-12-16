// Visual editor of the card: entry picker, title, default view and the provider switch.
// The picker lists this integration's entries through config_entries/get (dashboard editing is admin-only);
// when that list cannot be read it falls back to a text field for the entry ID.

import { languageOf, translator } from "./forecast-i18n.js";

const DOMAIN = "power_outage_forecast";

function field(label, control) {
  const wrapper = document.createElement("label");
  wrapper.className = "field";
  const span = document.createElement("span");
  span.textContent = label;
  wrapper.append(span, control);
  return wrapper;
}

const STYLE = `
  .form { display: grid; gap: 12px; padding: 8px 0; }
  .field { display: grid; gap: 4px; }
  .check { display: flex; gap: 8px; align-items: center; }
  select, input[type="text"] { font: inherit; padding: 8px; min-height: 36px; border-radius: 4px;
    border: 1px solid var(--divider-color, #ccc); color: var(--primary-text-color, #212121);
    background: var(--card-background-color, #fff); }
  input[type="checkbox"] { width: 20px; height: 20px; }
  .muted { color: var(--secondary-text-color, #555); }
`;

class PowerOutageForecastCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._entries = null;
    this._loading = false;
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._loadEntries();
      this._render();
    }
  }

  async _loadEntries() {
    if (this._loading || this._entries !== null || !this._hass) return;
    this._loading = true;
    try {
      const entries = await this._hass.callWS({ type: "config_entries/get", domain: DOMAIN });
      this._entries = entries.map((entry) => ({ id: entry.entry_id, title: entry.title, state: entry.state }));
    } catch {
      this._entries = false;
    } finally {
      this._loading = false;
      this._render();
    }
  }

  _changed(key, value) {
    const config = { ...this._config };
    if (value === "" || value === undefined) delete config[key];
    else config[key] = value;
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }

  _render() {
    const t = translator(languageOf(this._hass));
    const form = document.createElement("div");
    form.className = "form";

    if (Array.isArray(this._entries) && this._entries.length) {
      const select = document.createElement("select");
      select.dataset.testid = "entry-select";
      const placeholder = new Option("—", "");
      select.append(placeholder);
      for (const entry of this._entries) {
        select.append(new Option(entry.state === "loaded" ? entry.title : `${entry.title} (${entry.state})`, entry.id));
      }
      select.value = this._config.config_entry_id || "";
      select.addEventListener("change", () => this._changed("config_entry_id", select.value));
      form.append(field(t("editor_entry"), select));
    } else {
      if (Array.isArray(this._entries)) {
        const note = document.createElement("p");
        note.className = "muted";
        note.textContent = t("editor_no_entries");
        form.append(note);
      }
      const input = document.createElement("input");
      input.type = "text";
      input.dataset.testid = "entry-input";
      input.value = this._config.config_entry_id || "";
      input.addEventListener("change", () => this._changed("config_entry_id", input.value.trim()));
      form.append(field(t("editor_entry_id"), input));
    }

    const title = document.createElement("input");
    title.type = "text";
    title.value = this._config.title || "";
    title.addEventListener("change", () => this._changed("title", title.value));
    form.append(field(t("editor_title"), title));

    const view = document.createElement("select");
    view.append(new Option(t("view_week"), "week"), new Option(t("view_dates"), "dates"));
    view.value = this._config.view === "dates" ? "dates" : "week";
    view.addEventListener("change", () => this._changed("view", view.value));
    form.append(field(t("editor_view"), view));

    const provider = document.createElement("input");
    provider.type = "checkbox";
    provider.checked = this._config.show_provider !== false;
    provider.addEventListener("change", () => this._changed("show_provider", provider.checked));
    const check = field(t("editor_provider"), provider);
    check.className = "check";
    form.append(check);

    const style = document.createElement("style");
    style.textContent = STYLE;
    this.shadowRoot.replaceChildren(style, form);
  }
}

if (!customElements.get("power-outage-forecast-card-editor")) {
  customElements.define("power-outage-forecast-card-editor", PowerOutageForecastCardEditor);
}
