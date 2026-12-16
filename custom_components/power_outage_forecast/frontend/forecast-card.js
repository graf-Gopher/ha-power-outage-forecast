// Lovelace card `custom:power-outage-forecast-card`. Served locally by the integration; no CDN, no build step.
// Data comes from the authenticated WebSocket command power_outage_forecast/subscribe. The DOM is built with
// textContent only, so no value from Home Assistant is ever parsed as HTML.

import { STYLE, h, icon } from "./forecast-dom.js";
import "./forecast-editor.js";
import { grid, legend } from "./forecast-grid.js";
import { languageOf, translator } from "./forecast-i18n.js";
import { CATEGORIES, formatFrequency, historyRows, intervalLabel, lowCoverage, todayFigures, weekdayOf } from "./forecast-model.js";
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
    this._entered = false;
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
    const root = h("div", { class: this._payload && !this._entered ? "card enter" : "card" });
    if (this._payload) this._entered = true;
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
    const today = todayFigures(payload);
    root.append(this._header(payload));
    if (this._notice) root.append(h("p", { class: "notice", role: "status" }, t(this._notice)));
    if (this._error) root.append(h("p", { class: "notice bad", role: "status" }, this._errorText(this._error)));
    root.append(this._todayBlock(today));

    const section = h("section", { class: "block", "aria-label": t("history_heading"), "data-testid": "history" });
    section.append(h("h3", {}, icon("history"), t("history_heading")));
    if (matrix) {
      const coverage = matrix.coverage || {};
      section.append(
        h(
          "p",
          { class: "muted" },
          `${t("updated")}: ${this._time(matrix.generated_at, matrix.timezone)} · `,
          t("coverage", { days: coverage.days_with_data, window: coverage.window_days }),
        ),
      );
      if (lowCoverage(matrix)) section.append(h("p", { class: "notice" }, t("low_coverage")));
      section.append(this._viewToggle());
      section.append(this._historyGrid(historyRows(payload, this._view), today));
      section.append(legend(this._t, CATEGORIES, (c) => `c-${c}`, (c) => t(`cat_${c}`)));
      section.append(h("p", { class: "hint", id: "history-hint", role: "status", "aria-live": "polite" }, t("details_hint")));
      section.append(h("p", { class: "muted" }, t("uncertainty", { min: matrix.min_samples })));
    } else {
      section.append(h("p", { class: "notice bad", role: "status" }, t("no_forecast", { error: forecast.last_error || forecast.status })));
    }
    root.append(section);

    if (this._config.show_provider !== false) root.append(providerSection(this, payload));
  }

  /** Today block: risk of the current half-hour and expected outage hours today, from history. */
  _todayBlock(today) {
    const t = this._t;
    const section = h("section", { class: "block", "aria-label": t("today_heading"), "data-testid": "today" });
    section.append(h("h3", {}, icon("today"), t("today_heading")));
    if (!today) {
      section.append(h("p", { class: "muted" }, t("today_unavailable")));
      return section;
    }
    const hours = today.hours === null ? t("cat_unknown") : t("hours", { h: this._number(today.hours) });
    const stat = (testid, className, iconName, label, value, note) =>
      h(
        "div",
        { class: `stat ${className}`, "data-testid": testid },
        icon(iconName),
        h("div", {}, h("div", { class: "label" }, label), h("div", { class: "value" }, value), note ? h("div", { class: "muted" }, note) : null),
      );
    section.append(
      h(
        "div",
        { class: "stats" },
        stat("risk-now", `lvl-${today.category}`, "flash", t("risk_now"), this._tr("cat_", today.category), intervalLabel(today.slot, today.slot + 1)),
        stat(
          "expected-today",
          "neutral",
          "clock",
          t("expected_today"),
          hours,
          today.unknownHours > 0 && today.hours !== null ? t("today_unknown_part", { h: this._number(today.unknownHours) }) : null,
        ),
      ),
    );
    section.append(h("p", { class: "muted" }, t("today_note")));
    return section;
  }

  _number(value) {
    return new Intl.NumberFormat(this._locale(), { maximumFractionDigits: 1 }).format(value);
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

  _historyGrid(rows, today) {
    const t = this._t;
    const todayWeekday = today ? weekdayOf(today.date) : null;
    const isToday = (row) => today && (row.date ? row.date === today.date : row.weekday === todayWeekday);
    return grid(this,
      "history",
      t("history_grid_label"),
      rows.map((row) => ({
        key: row.key,
        label: this._rowLabel(row),
        values: row.categories,
        today: isToday(row),
        now: isToday(row) ? today.slot : null,
        className: (c) => `c-${c}`,
        cellLabel: (slot) => this._historyHint(row, slot),
        hint: (slot) => this._historyHint(row, slot),
      })),
      "history-hint",
    );
  }

  /** One line about a history cell: day, interval, category, frequency and samples. */
  _historyHint(row, slot) {
    const t = this._t;
    const cell = row.cells[slot] || {};
    const value = formatFrequency(cell.frequency_pct, this._language);
    return [
      `${this._rowLabel(row, false)}, ${intervalLabel(slot, slot + 1)}: ${this._tr("cat_", row.categories[slot])}`,
      value === null ? t("frequency_none") : t("frequency", { value }),
      t("samples", { n: cell.samples ?? 0, o: cell.outage_samples ?? 0 }),
    ].join(" · ");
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
