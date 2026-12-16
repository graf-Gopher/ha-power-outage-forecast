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

/** Local date ("YYYY-MM-DD") and half-hour slot of an instant in a time zone. */
export function localSlot(nowIso, timeZone) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(new Date(nowIso))
      .map((part) => [part.type, part.value]),
  );
  return { date: `${parts.year}-${parts.month}-${parts.day}`, slot: Number(parts.hour) * 2 + Math.floor(Number(parts.minute) / 30) };
}

/**
 * The two figures of the Today block, from the payload alone: the category of the current half-hour
 * and the hours of historical High slots today (as the Expected outage today sensor counts them).
 * Null when there is no matrix or projection for today; hours are null when the whole day is unknown.
 */
export function todayFigures(payload) {
  const matrix = payload?.forecast?.matrix;
  if (!matrix || !payload.now) return null;
  let local;
  try {
    local = localSlot(payload.now, matrix.timezone);
  } catch {
    return null;
  }
  const day = (payload.projection || []).find((item) => item.date === local.date);
  if (!day) return null;
  const count = (wanted) => day.categories.filter((c) => c === wanted).length;
  const unknown = count("unknown");
  return {
    date: day.date,
    slot: local.slot,
    category: day.categories[local.slot] || "unknown",
    hours: unknown === day.categories.length ? null : count("high") / 2,
    unknownHours: unknown / 2,
  };
}

/** Provider days in the order of the history rows: Monday..Sunday for the week view, by date otherwise. */
export function orderedProviderDays(days, view) {
  const list = [...(days || [])];
  if (view === "week") list.sort((a, b) => weekdayOf(a.date) - weekdayOf(b.date) || a.date.localeCompare(b.date));
  else list.sort((a, b) => a.date.localeCompare(b.date));
  return list;
}

/** Coverage is low when fewer days than the window, or warnings were raised. */
export function lowCoverage(matrix) {
  if (!matrix) return true;
  const coverage = matrix.coverage || {};
  return (coverage.warnings || []).length > 0 || coverage.days_with_data < coverage.window_days;
}
