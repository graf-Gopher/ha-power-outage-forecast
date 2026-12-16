// Pure helpers of the Power Outage Forecast card: no DOM, no Home Assistant objects.

export const SLOTS = 48;
export const CATEGORIES = ["high", "variable", "low", "unknown"];
export const PROVIDER_STATUSES = ["scheduled_off", "possible_off", "scheduled_on", "unknown"];

/** "HH:MM" of a slot boundary; boundary 48 is "24:00", never "00:00" of the next day. */
export function slotTime(index) {
  const minutes = index * 30;
  const hours = String(Math.floor(minutes / 60)).padStart(2, "0");
  return `${hours}:${String(minutes % 60).padStart(2, "0")}`;
}

/** "HH:MM–HH:MM" for slot indexes [start, end). */
export function intervalLabel(start, end) {
  return `${slotTime(start)}–${slotTime(end)}`;
}

/** [start, end) runs of consecutive slots where predicate(value, index) holds. */
export function runs(values, predicate) {
  const result = [];
  let start = null;
  values.forEach((value, index) => {
    if (predicate(value, index)) {
      if (start === null) start = index;
    } else if (start !== null) {
      result.push([start, index]);
      start = null;
    }
  });
  if (start !== null) result.push([start, values.length]);
  return result;
}

/** Interval labels of the slots whose value is one of `wanted`. */
export function intervalsOf(values, wanted) {
  const set = new Set(wanted);
  return runs(values, (value) => set.has(value)).map(([start, end]) => intervalLabel(start, end));
}

/** Table row of one day: every High, Variable, Low and Unknown period plus the High+Variable band. */
export function historyRow(categories) {
  return {
    high: intervalsOf(categories, ["high"]),
    variable: intervalsOf(categories, ["variable"]),
    band: intervalsOf(categories, ["high", "variable"]),
    low: intervalsOf(categories, ["low"]),
    unknown: intervalsOf(categories, ["unknown"]),
  };
}

/** Table row of one provider day. */
export function providerRow(statuses) {
  return {
    off: intervalsOf(statuses, ["scheduled_off"]),
    possible: intervalsOf(statuses, ["possible_off"]),
    on: intervalsOf(statuses, ["scheduled_on"]),
    unknown: intervalsOf(statuses, ["unknown"]),
  };
}

/** Frequency for display: one decimal; the category was derived from the unrounded value. */
export function formatFrequency(value, locale) {
  if (value === null || value === undefined) return null;
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 1, minimumFractionDigits: 0 }).format(value);
}

/** Weekday index (0 = Monday, as in Python) of an ISO date. */
export function weekdayOf(isoDate) {
  const day = new Date(`${isoDate}T00:00:00Z`).getUTCDay();
  return (day + 6) % 7;
}

/**
 * Rows of the historical heatmap: the typical week (Monday..Sunday) or the next
 * seven local dates. Each row keeps its weekday so cell details come from the matrix.
 */
export function historyRows(payload, view) {
  const matrix = payload?.forecast?.matrix;
  if (!matrix) return [];
  if (view === "dates") {
    return (payload.projection || []).map((day) => ({
      key: day.date,
      weekday: day.weekday,
      date: day.date,
      categories: day.categories,
      cells: matrix.slots[day.weekday],
    }));
  }
  return matrix.slots.map((cells, weekday) => ({
    key: `w${weekday}`,
    weekday,
    date: null,
    categories: cells.map((cell) => cell.category),
    cells,
  }));
}

/** Provider day for an ISO date, or undefined. */
export function providerDay(payload, isoDate) {
  return (payload?.provider?.days || []).find((day) => day.date === isoDate);
}

/** Projection day for an ISO date, or undefined. */
export function projectionDay(payload, isoDate) {
  return (payload?.projection || []).find((day) => day.date === isoDate);
}

/** Today and tomorrow (ISO dates) in a time zone, from the payload's server time. */
export function todayTomorrow(nowIso, timeZone) {
  const now = new Date(nowIso);
  const fmt = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" });
  const today = fmt.format(now);
  const next = new Date(`${today}T00:00:00Z`);
  next.setUTCDate(next.getUTCDate() + 1);
  return [today, next.toISOString().slice(0, 10)];
}

/** Coverage is low when fewer days than the window, or warnings were raised. */
export function lowCoverage(matrix) {
  if (!matrix) return true;
  const coverage = matrix.coverage || {};
  return (coverage.warnings || []).length > 0 || coverage.days_with_data < coverage.window_days;
}
