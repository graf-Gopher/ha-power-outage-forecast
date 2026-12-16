// Accessible heatmap grid of the card: roving tabindex, arrow/Home/End keys, a one-line hint on focus, tap or click.

import { h } from "./forecast-dom.js";
import { SLOTS, slotTime } from "./forecast-model.js";

/** Build one grid; `card` keeps the focused cell per grid and owns the hint element. A row may mark `now` (slot) and `today`. */
export function grid(card, name, label, rows, hintId) {
  const focus = card._focus[name] || { row: 0, slot: 0 };
  if (focus.row >= rows.length) focus.row = 0;
  const gridEl = h("div", { role: "grid", "aria-label": label, "aria-rowcount": rows.length + 1, "data-grid": name });
  const header = h("div", { role: "row" }, h("div", { role: "columnheader", class: "corner" }, ""));
  for (let slot = 0; slot < SLOTS; slot += 1) {
    header.append(h("div", { role: "columnheader", "aria-label": slotTime(slot) }, slot % 6 === 0 ? h("span", {}, slotTime(slot)) : null));
  }
  gridEl.append(header);
  rows.forEach((row, rowIndex) => {
    const rowEl = h("div", { role: "row", "data-row": row.key }, h("div", { role: "rowheader", class: row.today ? "today" : null }, row.label));
    row.values.forEach((value, slot) => {
      const cell = h("div", {
        role: "gridcell",
        class: slot === row.now ? `${row.className(value)} now` : row.className(value),
        tabindex: rowIndex === focus.row && slot === focus.slot ? "0" : "-1",
        "aria-label": row.cellLabel(slot),
        "aria-selected": "false",
        "aria-describedby": hintId,
        "aria-current": slot === row.now ? "time" : null,
        title: row.cellLabel(slot),
        "data-key": `${name}:${row.key}:${slot}`,
        "data-slot": slot,
        "data-value": value,
      });
      const select = () => selectCell(card, gridEl, name, rows, rowIndex, slot, hintId);
      cell.addEventListener("focus", select);
      cell.addEventListener("click", () => {
        cell.focus();
        select();
      });
      cell.addEventListener("keydown", (event) => onGridKey(event, gridEl, rows.length, rowIndex, slot, select));
      rowEl.append(cell);
    });
    gridEl.append(rowEl);
  });
  return h("div", { class: "scroll", role: "region", "aria-label": label, tabindex: "-1" }, gridEl);
}

export function selectCell(card, gridEl, name, rows, rowIndex, slot, hintId) {
  card._focus[name] = { row: rowIndex, slot };
  for (const el of gridEl.querySelectorAll('[role="gridcell"]')) {
    const active = el.dataset.key === `${name}:${rows[rowIndex].key}:${slot}`;
    el.setAttribute("tabindex", active ? "0" : "-1");
    el.setAttribute("aria-selected", String(active));
  }
  const hint = card.shadowRoot.getElementById(hintId);
  if (hint) hint.textContent = rows[rowIndex].hint(slot);
}

export function onGridKey(event, gridEl, rowCount, rowIndex, slot, select) {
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
  const target = gridEl.querySelectorAll('[role="row"]')[row + 1]?.querySelectorAll('[role="gridcell"]')[col];
  target?.focus();
}

export function legend(t, values, className, label) {
  return h(
    "div",
    { class: "legend", role: "list", "aria-label": t("legend") },
    values.map((value) => h("span", { role: "listitem" }, h("span", { class: `sw ${className(value)}`, "aria-hidden": "true" }), label(value))),
  );
}
