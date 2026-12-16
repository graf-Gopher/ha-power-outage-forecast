// Provider part of the card: dated schedule heatmap and table, freshness, address notice, today/tomorrow comparison.

import { h } from "./forecast-dom.js";
import { grid, legend } from "./forecast-grid.js";
import { PROVIDER_STATUSES, intervalLabel, intervalsOf, projectionDay, providerDay, providerRow, todayTomorrow, weekdayOf } from "./forecast-model.js";

export function providerSection(card, payload) {
  const t = card._t;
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
  if (provider.last_success) facts.push(t("provider_last_success", { time: card._time(provider.last_success, tz) }));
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
        ? t("address_outage", { kind: outage.kind, start: card._time(outage.start, tz), end: card._time(outage.end, tz) })
        : t("address_none"),
    ),
  );

  const days = provider.days || [];
  const rows = days.map((day) => ({
    key: day.date,
    label: `${card._rowLabel({ weekday: weekdayOf(day.date), date: day.date })} · ${card._tr("source_", day.source)}`,
    values: day.slots,
    className: (s) => `s-${s}`,
    cellLabel: (slot) =>
      `${card._date(day.date)} ${intervalLabel(slot, slot + 1)}: ${card._tr("st_", day.slots[slot])} (${card._tr("source_", day.source)})`,
    details: (slot) => [
      h("strong", {}, `${card._date(day.date)}, ${intervalLabel(slot, slot + 1)}: ${card._tr("st_", day.slots[slot])}`),
      h("br"),
      `${t("col_source")}: ${card._sourceText(day.source, provider.stale)}`,
    ],
  }));
  if (rows.length) {
    section.append(grid(card, "provider", t("provider_grid_label"), rows, "provider-details"));
    section.append(legend(card._t, PROVIDER_STATUSES, (s) => `s-${s}`, (s) => t(`st_${s}`)));
    section.append(h("div", { class: "details", id: "provider-details", role: "status", "aria-live": "polite" }, t("details_hint")));
    section.append(providerTable(card, days));
  }
  section.append(comparison(card, payload));
  return section;
}

export function providerTable(card, days) {
  const t = card._t;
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
            h("th", { scope: "row" }, card._rowLabel({ weekday: weekdayOf(day.date), date: day.date }, false)),
            h("td", {}, t(`source_${day.source}`)),
            columns.map(([key]) => h("td", {}, periods[key].length ? periods[key].join(", ") : t("none"))),
          );
        }),
      ),
    ),
  );
}

export function comparison(card, payload) {
  const t = card._t;
  const provider = payload.provider;
  const [today, tomorrow] = todayTomorrow(payload.now, provider.timezone);
  const join = (list) => (list?.length ? list.join(", ") : t("none"));
  const block = (isoDate, label) => {
    const day = providerDay(payload, isoDate);
    const projection = projectionDay(payload, isoDate);
    const mismatch = (provider.comparison || []).find((item) => item.date === isoDate);
    const items = [
      [t("col_source"), day ? card._sourceText(day.source, provider.stale) : t("source_none")],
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
      h("h4", {}, `${t(label)} · ${card._date(isoDate)}`),
      h("dl", {}, items.map(([term, value]) => [h("dt", {}, term), h("dd", {}, value)])),
      mismatch ? null : h("p", { class: "muted" }, t("compare_unavailable")),
    );
  };
  return h("div", {}, h("h3", {}, t("compare_heading")), h("div", { class: "compare" }, block(today, "today"), block(tomorrow, "tomorrow")));
}
