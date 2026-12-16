// Lovelace card `custom:power-outage-forecast-card`. Served locally by the integration; no CDN, no build step.
// Data comes from the authenticated WebSocket command power_outage_forecast/subscribe. The DOM is built with
// textContent only, so no value from Home Assistant is ever parsed as HTML.

import { STYLE, h } from "./forecast-dom.js";
import "./forecast-editor.js";
import { grid, legend } from "./forecast-grid.js";
import { languageOf, translator } from "./forecast-i18n.js";
import { CATEGORIES, formatFrequency, historyRow, historyRows, intervalLabel, lowCoverage } from "./forecast-model.js";
import { providerSection } from "./forecast-provider.js";

const CARD_TAG = "power-outage-forecast-card";
const SUBSCRIBE = "power_outage_forecast/subscribe";
const RETRY_MS = 30000;
const RESUBSCRIBE_MS = 5000;

class PowerOutageForecastCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._payload = null;
    this._error = null;
    this._notice = null;
    this._unsub = null;
    this._subscribing = false;
    this._retryAt = 0;
    this._timer = null;
    this._generation = 0;
    this._view = "week";
    this._focus = {};
    this._language = "en";
    this._t = translator("en");
  }

  static getConfigElement() {
    return document.createElement("power-outage-forecast-card-editor");
  }

  static async getStubConfig(hass) {
    try {
      const entries = await hass.callWS({ type: "config_entries/get", domain: "power_outage_forecast" });
      const entry = entries.find((item) => item.state === "loaded") || entries[0];
      return { config_entry_id: entry?.entry_id || "" };
    } catch {
      return { config_entry_id: "" };
    }
  }

  setConfig(config) {
    if (!config || typeof config !== "object") throw new Error("Invalid configuration");
    const previous = this._config?.config_entry_id;
    this._config = { show_provider: true, view: "week", ...config };
    this._view = this._config.view === "dates" ? "dates" : "week";
    if (previous !== this._config.config_entry_id) {
      this._unsubscribe();
      this._payload = null;
      this._error = null;
    }
    this._subscribe();
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const language = languageOf(hass);
    if (language !== this._language) {
      this._language = language;
      this._t = translator(language);
      this._render();
    }
    if (!this._unsub && Date.now() >= this._retryAt) this._subscribe();
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    this._subscribe();
    this._render();
  }

  disconnectedCallback() {
    this._unsubscribe();
  }

  getCardSize() {
    return 14;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  // --- subscription ---------------------------------------------------------------------

  async _subscribe() {
    const entryId = this._config?.config_entry_id;
    if (this._unsub || this._subscribing || !this._hass?.connection || !entryId || !this.isConnected) return;
    this._subscribing = true;
    const generation = ++this._generation;
    try {
      const unsub = await this._hass.connection.subscribeMessage((event) => this._onEvent(event, generation), {
        type: SUBSCRIBE,
        config_entry_id: entryId,
      });
      if (generation !== this._generation || !this.isConnected) {
        unsub();
        return;
      }
      this._unsub = unsub;
      this._error = null;
    } catch (err) {
      if (generation !== this._generation) return;
      this._error = err?.code || "unknown_error";
      // Retry on a timer too: a quiet dashboard may get no new hass object for a long time.
      // After an unload the entry is usually back within seconds, so ask again sooner.
      const delay = this._notice === "unloaded" ? RESUBSCRIBE_MS : RETRY_MS;
      this._retryAt = Date.now() + delay;
      clearTimeout(this._timer);
      this._timer = setTimeout(() => this._subscribe(), delay);
    } finally {
      this._subscribing = false;
      this._render();
    }
  }

  _unsubscribe() {
    this._generation += 1;
    clearTimeout(this._timer);
    this._timer = null;
    const unsub = this._unsub;
    this._unsub = null;
    if (unsub) {
      Promise.resolve()
        .then(() => unsub())
        .catch(() => undefined);
    }
  }

  _onEvent(event, generation) {
    if (generation !== this._generation) return;
    if (event?.kind === "update") {
      this._payload = event.data;
      this._notice = null;
    } else if (event?.kind === "unloaded") {
      // The server closed this subscription; ask again shortly for the reloaded entry.
      this._unsub = null;
      this._notice = "unloaded";
      clearTimeout(this._timer);
      this._timer = setTimeout(() => this._subscribe(), RESUBSCRIBE_MS);
    }
    this._render();
  }

  // --- rendering ------------------------------------------------------------------------

  _render() {
    if (!this.shadowRoot) return;
    const t = this._t;
    const card = h("ha-card", { lang: this._language });
    const root = h("div", { class: "card" });
    card.append(root);
    if (!this._config?.config_entry_id) {
      root.append(h("p", {}, t("no_entry")));
    } else if (this._error && !this._payload) {
      root.append(h("p", { class: "notice bad", role: "alert" }, this._errorText(this._error)));
    } else if (this._payload) {
      this._renderPayload(root);
    } else {
      root.append(h("p", { class: "muted" }, "…"));
    }
    const focused = this.shadowRoot.activeElement?.dataset?.key;
    this.shadowRoot.replaceChildren(h("style", {}, STYLE), card);
    if (focused) this.shadowRoot.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus();
  }

  /** Translated label of a value with a key prefix, e.g. _tr("cat_", "high"). */
  _tr(prefix, value) {
    return this._t(prefix + value);
  }

  /** Source of a provider day, marked stale when the snapshot is. */
  _sourceText(source, stale) {
    const text = this._tr("source_", source);
    return stale ? `${text} · ${this._t("status_stale")}` : text;
  }

  _errorText(code) {
    const t = this._t;
    if (code === "not_found") return t("error_not_found");
    if (code === "not_loaded") return t("error_not_loaded");
    return t("error_unknown", { code });
  }

  _renderPayload(root) {
    const t = this._t;
    const payload = this._payload;
    const forecast = payload.forecast || {};
    const matrix = forecast.matrix;
    root.append(this._header(payload));
    if (this._notice) root.append(h("p", { class: "notice", role: "status" }, t(this._notice)));
    if (this._error) root.append(h("p", { class: "notice bad", role: "status" }, this._errorText(this._error)));
    root.append(h("p", { class: "muted" }, t("grid_note")));

    root.append(h("h3", {}, t("history_heading")));
    if (matrix) {
      const coverage = matrix.coverage || {};
      root.append(
        h(
          "p",
          { class: "muted" },
          `${t("updated")}: ${this._time(matrix.generated_at, matrix.timezone)} · `,
          t("coverage", { days: coverage.days_with_data, window: coverage.window_days }),
        ),
      );
      if (lowCoverage(matrix)) root.append(h("p", { class: "notice" }, t("low_coverage")));
      root.append(this._viewToggle());
      const rows = historyRows(payload, this._view);
      root.append(this._historyGrid(rows, matrix));
      root.append(legend(this._t, CATEGORIES, (c) => `c-${c}`, (c) => t(`cat_${c}`)));
      root.append(h("div", { class: "details", id: "history-details", role: "status", "aria-live": "polite" }, t("details_hint")));
      root.append(h("p", { class: "muted" }, t("uncertainty", { min: matrix.min_samples })));
      root.append(this._historyTable(rows));
    } else {
      root.append(h("p", { class: "notice bad", role: "status" }, t("no_forecast", { error: forecast.last_error || forecast.status })));
    }

    if (this._config.show_provider !== false) root.append(providerSection(this, payload));
  }

  _header(payload) {
    const t = this._t;
    const status = payload.forecast?.status || "error";
    const grid = payload.grid?.state || "unknown";
    const statusClass = { ok: "chip", stale: "chip warn" }[status] || "chip bad";
    const gridClass = { grid: "chip", outage: "chip bad" }[grid] || "chip warn";
    return h(
      "div",
      { class: "header" },
      h("h2", {}, this._config.title || payload.title || t("card_name")),
      h(
        "div",
        { class: "chips" },
        h("span", { class: statusClass, "data-testid": "forecast-status" }, this._tr("status_", status)),
        h("span", { class: gridClass, "data-testid": "grid-status" }, `${t("grid_label")}: ${this._tr("grid_", grid)}`),
      ),
    );
  }

  _viewToggle() {
    const t = this._t;
    const button = (view, label) =>
      h(
        "button",
        {
          type: "button",
          "data-key": `toggle:${view}`,
          "aria-pressed": String(this._view === view),
          onclick: () => {
            this._view = view;
            this._render();
          },
        },
        label,
      );
    return h(
      "div",
      { class: "toggle", role: "group", "aria-label": t("view_label") },
      button("week", t("view_week")),
      button("dates", t("view_dates")),
    );
  }

  _rowLabel(row, short = true) {
    const t = this._t;
    const name = t(short ? "weekdays_short" : "weekdays")[row.weekday];
    return row.date ? `${name} ${this._date(row.date)}` : name;
  }

  _historyGrid(rows, matrix) {
    const t = this._t;
    const describe = (row, slot) => this._historyDetails(row, slot, matrix);
    return grid(this,
      "history",
      t("history_grid_label"),
      rows.map((row) => ({
        key: row.key,
        label: this._rowLabel(row),
        values: row.categories,
        className: (c) => `c-${c}`,
        cellLabel: (slot) => `${this._rowLabel(row, false)} ${intervalLabel(slot, slot + 1)}: ${this._tr("cat_", row.categories[slot])}`,
        details: (slot) => describe(row, slot),
      })),
      "history-details",
    );
  }

  _historyDetails(row, slot, matrix) {
    const t = this._t;
    const cell = row.cells[slot] || {};
    const category = row.categories[slot];
    const value = formatFrequency(cell.frequency_pct, this._language);
    return [
      h("strong", {}, `${this._rowLabel(row, false)}, ${intervalLabel(slot, slot + 1)}: ${this._tr("cat_", category)}`),
      h("br"),
      value === null ? t("frequency_none") : t("frequency", { value }),
      " · ",
      t("samples", { n: cell.samples ?? 0, o: cell.outage_samples ?? 0 }),
      h("br"),
      h("span", { class: "muted" }, t("uncertainty", { min: matrix.min_samples })),
    ];
  }

  /** Accessible grid: roving tabindex, arrow/Home/End keys, details on focus, tap or click. */
  _historyTable(rows) {
    const t = this._t;
    const columns = ["high", "variable", "band", "low", "unknown"];
    const caption = this._view === "dates" ? t("table_caption_dates") : t("table_caption_week");
    return h(
      "div",
      { class: "scroll" },
      h(
        "table",
        { "data-testid": "history-table" },
        h("caption", {}, caption),
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, t("col_day")), columns.map((c) => h("th", { scope: "col" }, t(`cat_${c}`))))),
        h(
          "tbody",
          {},
          rows.map((row) => {
            const periods = historyRow(row.categories);
            return h(
              "tr",
              {},
              h("th", { scope: "row" }, this._rowLabel(row, false)),
              columns.map((c) => h("td", {}, periods[c].length ? periods[c].join(", ") : t("none"))),
            );
          }),
        ),
      ),
    );
  }

  _time(iso, timeZone) {
    if (!iso) return this._t("none");
    try {
      return new Intl.DateTimeFormat(this._locale(), {
        timeZone,
        dateStyle: "short",
        timeStyle: "short",
        hourCycle: "h23",
      }).format(new Date(iso));
    } catch {
      return iso;
    }
  }

  _date(isoDate) {
    return new Intl.DateTimeFormat(this._locale(), { timeZone: "UTC", day: "2-digit", month: "2-digit" }).format(new Date(`${isoDate}T00:00:00Z`));
  }

  _locale() {
    return this._language === "uk" ? "uk-UA" : "en-GB";
  }
}

if (!customElements.get(CARD_TAG)) {
  customElements.define(CARD_TAG, PowerOutageForecastCard);
  globalThis.customCards = globalThis.customCards || [];
  const t = translator(languageOf({ language: document.documentElement.lang }));
  globalThis.customCards.push({
    type: CARD_TAG,
    name: t("card_name"),
    description: t("card_description"),
    preview: false,
    documentationURL: "https://github.com/graf-Gopher/ha-power-outage-forecast#dashboard-card",
  });
}
