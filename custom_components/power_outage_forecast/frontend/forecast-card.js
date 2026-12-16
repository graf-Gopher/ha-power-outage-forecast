// Lovelace card `custom:power-outage-forecast-card`. Served locally by the integration; no CDN, no build step.
// Data comes from the authenticated WebSocket command power_outage_forecast/subscribe. The DOM is built with
// textContent only, so no value from Home Assistant is ever parsed as HTML.

import "./forecast-editor.js";
import { languageOf, translator } from "./forecast-i18n.js";
import {
  CATEGORIES,
  PROVIDER_STATUSES,
  SLOTS,
  formatFrequency,
  historyRow,
  historyRows,
  intervalLabel,
  intervalsOf,
  lowCoverage,
  projectionDay,
  providerDay,
  providerRow,
  slotTime,
  todayTomorrow,
  weekdayOf,
} from "./forecast-model.js";

const CARD_TAG = "power-outage-forecast-card";
const SUBSCRIBE = "power_outage_forecast/subscribe";
const RETRY_MS = 30000;
const RESUBSCRIBE_MS = 5000;

/** Element factory: h("div", {class: "x", onclick: fn, "aria-label": "y"}, child, "text"). */
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on") && typeof value === "function") el.addEventListener(name.slice(2), value);
    else el.setAttribute(name, value === true ? "" : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

const STYLE = `
  :host {
    --pof-high: var(--error-color, #db4437);
    --pof-variable: var(--warning-color, #ffa600);
    --pof-low: var(--success-color, #43a047);
    --pof-unknown: var(--disabled-color, #9e9e9e);
    --pof-cell: 12px;
    display: block;
  }
  @media (pointer: coarse) { :host { --pof-cell: 24px; } }
  ha-card, .card { display: block; padding: 16px; color: var(--primary-text-color, #212121);
    background: var(--ha-card-background, var(--card-background-color, #fff));
    border-radius: var(--ha-card-border-radius, 12px); }
  h2 { font-size: 1.2em; margin: 0; font-weight: 500; }
  h3 { font-size: 1em; margin: 16px 0 8px; font-weight: 500; }
  p { margin: 4px 0; }
  .header { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip { border: 1px solid var(--divider-color, #ccc); border-radius: 12px; padding: 2px 10px; font-size: 0.85em; }
  .chip.warn { border-color: var(--pof-variable); }
  .chip.bad { border-color: var(--pof-high); }
  .muted { color: var(--secondary-text-color, #555); font-size: 0.9em; }
  .notice { border-left: 4px solid var(--pof-variable); padding: 4px 8px; margin: 8px 0; }
  .notice.bad { border-left-color: var(--pof-high); }
  .toggle { display: inline-flex; margin: 12px 0 4px; border: 1px solid var(--divider-color, #ccc); border-radius: 8px; overflow: hidden; }
  .toggle button { font: inherit; color: inherit; background: none; border: 0; padding: 8px 12px; min-height: 36px; cursor: pointer; }
  .toggle button[aria-pressed="true"] { background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); }
  button:focus-visible, [role="gridcell"]:focus-visible { outline: 3px solid var(--primary-color, #03a9f4); outline-offset: 1px; }
  .scroll { overflow-x: auto; }
  [role="grid"] { display: grid; grid-template-columns: max-content repeat(${SLOTS}, minmax(var(--pof-cell), 1fr)); gap: 1px;
    align-items: stretch; min-width: calc(${SLOTS} * (var(--pof-cell) + 1px) + 7em); }
  [role="row"] { display: contents; }
  [role="rowheader"] { position: sticky; left: 0; z-index: 1; padding: 0 6px 0 0; font-size: 0.8em; white-space: nowrap;
    background: var(--ha-card-background, var(--card-background-color, #fff)); display: flex; align-items: center; }
  [role="columnheader"] { position: relative; min-width: 0; height: 1.3em; font-size: 0.7em; color: var(--secondary-text-color, #555); }
  [role="columnheader"] span { position: absolute; left: 0; white-space: nowrap; }
  [role="gridcell"] { min-height: var(--pof-cell); cursor: pointer; border-radius: 2px; }
  [role="gridcell"][aria-selected="true"] { outline: 2px solid var(--primary-text-color, #212121); outline-offset: -1px; }
  .c-high, .s-scheduled_off { background: var(--pof-high);
    background-image: repeating-linear-gradient(45deg, rgba(0,0,0,.28) 0 2px, transparent 2px 5px); }
  .c-variable, .s-possible_off { background: var(--pof-variable); }
  .c-low, .s-scheduled_on { background: var(--pof-low); }
  .c-unknown, .s-unknown { background: var(--pof-unknown);
    background-image: radial-gradient(rgba(255,255,255,.55) 1px, transparent 1.2px); background-size: 4px 4px; }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; margin: 8px 0; font-size: 0.85em; }
  .legend span.sw { display: inline-block; width: 14px; height: 14px; border-radius: 2px; vertical-align: middle; margin-right: 4px; }
  .details { min-height: 3em; margin: 8px 0; padding: 8px; border-radius: 8px; background: var(--secondary-background-color, #f5f5f5); }
  .details strong { font-weight: 600; }
  table { border-collapse: collapse; width: 100%; font-size: 0.85em; }
  caption { text-align: left; font-weight: 500; padding: 4px 0; }
  th, td { border-bottom: 1px solid var(--divider-color, #ddd); padding: 4px 6px; text-align: left; vertical-align: top; }
  .compare { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 8px; }
  .compare section { border: 1px solid var(--divider-color, #ddd); border-radius: 8px; padding: 8px; }
  .compare h4 { margin: 0 0 4px; font-size: 0.95em; font-weight: 500; }
  dl { margin: 0; display: grid; grid-template-columns: max-content 1fr; gap: 2px 8px; font-size: 0.85em; }
  dt { color: var(--secondary-text-color, #555); }
  dd { margin: 0; }
`;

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
      root.append(this._legend(CATEGORIES, (c) => `c-${c}`, (c) => t(`cat_${c}`)));
      root.append(h("div", { class: "details", id: "history-details", role: "status", "aria-live": "polite" }, t("details_hint")));
      root.append(h("p", { class: "muted" }, t("uncertainty", { min: matrix.min_samples })));
      root.append(this._historyTable(rows));
    } else {
      root.append(h("p", { class: "notice bad", role: "status" }, t("no_forecast", { error: forecast.last_error || forecast.status })));
    }

    if (this._config.show_provider !== false) root.append(this._providerSection(payload));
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
    return this._grid(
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
  _grid(name, label, rows, detailsId) {
    const focus = this._focus[name] || { row: 0, slot: 0 };
    if (focus.row >= rows.length) focus.row = 0;
    const grid = h("div", { role: "grid", "aria-label": label, "aria-rowcount": rows.length + 1, "data-grid": name });
    const header = h("div", { role: "row" }, h("div", { role: "columnheader" }, ""));
    for (let slot = 0; slot < SLOTS; slot += 1) {
      header.append(h("div", { role: "columnheader", "aria-label": slotTime(slot) }, slot % 6 === 0 ? h("span", {}, slotTime(slot)) : null));
    }
    grid.append(header);
    rows.forEach((row, rowIndex) => {
      const rowEl = h("div", { role: "row", "data-row": row.key }, h("div", { role: "rowheader" }, row.label));
      row.values.forEach((value, slot) => {
        const cell = h("div", {
          role: "gridcell",
          class: row.className(value),
          tabindex: rowIndex === focus.row && slot === focus.slot ? "0" : "-1",
          "aria-label": row.cellLabel(slot),
          "aria-selected": "false",
          "aria-describedby": detailsId,
          title: row.cellLabel(slot),
          "data-key": `${name}:${row.key}:${slot}`,
          "data-slot": slot,
          "data-value": value,
        });
        const select = () => this._select(grid, name, rows, rowIndex, slot, detailsId);
        cell.addEventListener("focus", select);
        cell.addEventListener("click", () => {
          cell.focus();
          select();
        });
        cell.addEventListener("keydown", (event) => this._onGridKey(event, grid, rows.length, rowIndex, slot, select));
        rowEl.append(cell);
      });
      grid.append(rowEl);
    });
    return h("div", { class: "scroll", role: "region", "aria-label": label, tabindex: "-1" }, grid);
  }

  _select(grid, name, rows, rowIndex, slot, detailsId) {
    this._focus[name] = { row: rowIndex, slot };
    for (const el of grid.querySelectorAll('[role="gridcell"]')) {
      const active = el.dataset.key === `${name}:${rows[rowIndex].key}:${slot}`;
      el.setAttribute("tabindex", active ? "0" : "-1");
      el.setAttribute("aria-selected", String(active));
    }
    const details = this.shadowRoot.getElementById(detailsId);
    if (details) details.replaceChildren(...[rows[rowIndex].details(slot)].flat());
  }

  _onGridKey(event, grid, rowCount, rowIndex, slot, select) {
    let row = rowIndex;
    let col = slot;
    switch (event.key) {
      case "ArrowRight":
        col = Math.min(SLOTS - 1, slot + 1);
        break;
      case "ArrowLeft":
        col = Math.max(0, slot - 1);
        break;
      case "ArrowDown":
        row = Math.min(rowCount - 1, rowIndex + 1);
        break;
      case "ArrowUp":
        row = Math.max(0, rowIndex - 1);
        break;
      case "Home":
        col = 0;
        if (event.ctrlKey) row = 0;
        break;
      case "End":
        col = SLOTS - 1;
        if (event.ctrlKey) row = rowCount - 1;
        break;
      case "Enter":
      case " ":
        event.preventDefault();
        select();
        return;
      default:
        return;
    }
    event.preventDefault();
    const target = grid.querySelectorAll('[role="row"]')[row + 1]?.querySelectorAll('[role="gridcell"]')[col];
    target?.focus();
  }

  _legend(values, className, label) {
    const t = this._t;
    return h(
      "div",
      { class: "legend", role: "list", "aria-label": t("legend") },
      values.map((value) => h("span", { role: "listitem" }, h("span", { class: `sw ${className(value)}`, "aria-hidden": "true" }), label(value))),
    );
  }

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

  _providerSection(payload) {
    const t = this._t;
    const provider = payload.provider;
    const section = h("section", { "aria-label": t("provider_heading"), "data-testid": "provider" });
    const heading = provider?.group ? `${t("provider_heading")} (${t("provider_group", { group: provider.group })})` : t("provider_heading");
    section.append(h("h3", {}, heading));
    if (!provider) {
      section.append(h("p", { class: "muted" }, t("provider_none")));
      return section;
    }
    const tz = provider.timezone;
    section.append(
      h("p", { class: provider.stale ? "notice" : "muted", "data-testid": "provider-freshness" }, provider.stale ? t("provider_stale") : t("provider_fresh")),
    );
    const facts = [];
    if (provider.last_success) facts.push(t("provider_last_success", { time: this._time(provider.last_success, tz) }));
    if (provider.origin) facts.push(t("provider_origin", { origin: provider.origin }));
    if (facts.length) section.append(h("p", { class: "muted" }, facts.join(" · ")));
    if (provider.schedule_hidden) section.append(h("p", { class: "notice" }, t("provider_hidden")));
    if (provider.external_operator) section.append(h("p", { class: "notice" }, t("provider_external")));
    if (provider.error) section.append(h("p", { class: "notice bad" }, t("provider_error", { error: provider.error })));
    const outage = provider.address_outage;
    section.append(
      h(
        "p",
        { class: outage ? "notice bad" : "muted", "data-testid": "address-outage" },
        outage
          ? t("address_outage", { kind: outage.kind, start: this._time(outage.start, tz), end: this._time(outage.end, tz) })
          : t("address_none"),
      ),
    );

    const days = provider.days || [];
    const rows = days.map((day) => ({
      key: day.date,
      label: `${this._rowLabel({ weekday: weekdayOf(day.date), date: day.date })} · ${this._tr("source_", day.source)}`,
      values: day.slots,
      className: (s) => `s-${s}`,
      cellLabel: (slot) =>
        `${this._date(day.date)} ${intervalLabel(slot, slot + 1)}: ${this._tr("st_", day.slots[slot])} (${this._tr("source_", day.source)})`,
      details: (slot) => [
        h("strong", {}, `${this._date(day.date)}, ${intervalLabel(slot, slot + 1)}: ${this._tr("st_", day.slots[slot])}`),
        h("br"),
        `${t("col_source")}: ${this._sourceText(day.source, provider.stale)}`,
      ],
    }));
    if (rows.length) {
      section.append(this._grid("provider", t("provider_grid_label"), rows, "provider-details"));
      section.append(this._legend(PROVIDER_STATUSES, (s) => `s-${s}`, (s) => t(`st_${s}`)));
      section.append(h("div", { class: "details", id: "provider-details", role: "status", "aria-live": "polite" }, t("details_hint")));
      section.append(this._providerTable(days));
    }
    section.append(this._comparison(payload));
    return section;
  }

  _providerTable(days) {
    const t = this._t;
    const columns = [
      ["off", "st_scheduled_off"],
      ["possible", "st_possible_off"],
      ["on", "st_scheduled_on"],
      ["unknown", "st_unknown"],
    ];
    return h(
      "div",
      { class: "scroll" },
      h(
        "table",
        { "data-testid": "provider-table" },
        h("caption", {}, t("provider_table_caption")),
        h(
          "thead",
          {},
          h("tr", {}, h("th", { scope: "col" }, t("col_day")), h("th", { scope: "col" }, t("col_source")), columns.map(([, key]) => h("th", { scope: "col" }, t(key)))),
        ),
        h(
          "tbody",
          {},
          days.map((day) => {
            const periods = providerRow(day.slots);
            return h(
              "tr",
              {},
              h("th", { scope: "row" }, this._rowLabel({ weekday: weekdayOf(day.date), date: day.date }, false)),
              h("td", {}, t(`source_${day.source}`)),
              columns.map(([key]) => h("td", {}, periods[key].length ? periods[key].join(", ") : t("none"))),
            );
          }),
        ),
      ),
    );
  }

  _comparison(payload) {
    const t = this._t;
    const provider = payload.provider;
    const [today, tomorrow] = todayTomorrow(payload.now, provider.timezone);
    const join = (list) => (list?.length ? list.join(", ") : t("none"));
    const block = (isoDate, label) => {
      const day = providerDay(payload, isoDate);
      const projection = projectionDay(payload, isoDate);
      const mismatch = (provider.comparison || []).find((item) => item.date === isoDate);
      const items = [
        [t("col_source"), day ? this._sourceText(day.source, provider.stale) : t("source_none")],
        [t("compare_schedule"), join(day && intervalsOf(day.slots, ["scheduled_off"]))],
        [t("compare_possible"), join(day && intervalsOf(day.slots, ["possible_off"]))],
        [t("compare_history"), join(projection && intervalsOf(projection.categories, ["high"]))],
      ];
      if (mismatch) {
        items.push(
          [t("compare_off_vs_low"), join(mismatch.scheduled_off_vs_low)],
          [t("compare_on_vs_high"), join(mismatch.scheduled_on_vs_high)],
        );
      }
      return h(
        "section",
        { "data-testid": `compare-${label}` },
        h("h4", {}, `${t(label)} · ${this._date(isoDate)}`),
        h("dl", {}, items.map(([term, value]) => [h("dt", {}, term), h("dd", {}, value)])),
        mismatch ? null : h("p", { class: "muted" }, t("compare_unavailable")),
      );
    };
    return h("div", {}, h("h3", {}, t("compare_heading")), h("div", { class: "compare" }, block(today, "today"), block(tomorrow, "tomorrow")));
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
