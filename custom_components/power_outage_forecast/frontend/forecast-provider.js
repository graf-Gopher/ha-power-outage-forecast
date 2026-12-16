// Provider part of the card: dated schedule heatmap in the same row order as the history, freshness and notices.

import { h, icon } from "./forecast-dom.js";
import { grid, legend } from "./forecast-grid.js";
import { PROVIDER_STATUSES, alignedProviderDays, historyRows, intervalLabel, localSlot } from "./forecast-model.js";

/** Current date and slot in the provider's time zone, or null. */
function nowIn(payload, timeZone) {
  try {
    return localSlot(payload.now, timeZone);
  } catch {
    return null;
  }
}

export function providerSection(card, payload) {
  const t = card._t;
  const provider = payload.provider;
  const section = h("section", { class: "block", "aria-label": t("provider_heading"), "data-testid": "provider" });
  const heading = provider?.group ? `${t("provider_heading")} (${t("provider_group", { group: provider.group })})` : t("provider_heading");
  section.append(h("h3", {}, icon("tower"), heading));
  if (!provider) {
    section.append(h("p", { class: "muted" }, t("provider_none")));
    return section;
  }
  const tz = provider.timezone;
  const facts = [provider.stale ? t("provider_stale") : t("provider_fresh")];
  if (provider.last_success) facts.push(t("provider_last_success", { time: card._time(provider.last_success, tz) }));
  if (provider.origin) facts.push(t("provider_origin", { origin: provider.origin }));
  section.append(h("p", { class: provider.stale ? "notice" : "muted", "data-testid": "provider-freshness" }, facts.join(" · ")));
  if (provider.schedule_hidden) section.append(h("p", { class: "notice" }, t("provider_hidden")));
  if (provider.external_operator) section.append(h("p", { class: "notice" }, t("provider_external")));
  if (provider.error) section.append(h("p", { class: "notice bad" }, t("provider_error", { error: provider.error })));
  const outage = provider.address_outage;
  if (outage) {
    section.append(
      h(
        "p",
        { class: "notice bad", "data-testid": "address-outage" },
        t("address_outage", { kind: outage.kind, start: card._time(outage.start, tz), end: card._time(outage.end, tz) }),
      ),
    );
  }

  const now = nowIn(payload, tz);
  const describe = (day, slot) =>
    `${card._rowLabel(day, false)}, ${intervalLabel(slot, slot + 1)}: ` +
    `${card._tr("st_", day.slots[slot])} · ${card._sourceText(day.source, provider.stale && !day.placeholder)}`;
  const historyDates = historyRows(payload, "dates").map((row) => row.date);
  const days = provider.days?.length ? alignedProviderDays(provider.days, card._view, historyDates) : [];
  const rows = days.map((day) => ({
    key: day.date || `w${day.weekday}`,
    label: card._rowLabel(day),
    values: day.slots,
    today: now?.date === day.date,
    now: now?.date === day.date ? now.slot : null,
    className: (s) => `s-${s}`,
    cellLabel: (slot) => describe(day, slot),
    hint: (slot) => describe(day, slot),
  }));
  if (rows.length) {
    section.append(grid(card, "provider", t("provider_grid_label"), rows, "provider-hint"));
    section.append(legend(card._t, PROVIDER_STATUSES, (s) => `s-${s}`, (s) => t(`st_${s}`)));
    section.append(h("p", { class: "hint", id: "provider-hint", role: "status", "aria-live": "polite" }, t("details_hint")));
  }
  return section;
}
