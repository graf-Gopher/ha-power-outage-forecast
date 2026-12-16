// DOM helpers and styles of the card. Every value goes in as a text node or an attribute, never as HTML.

import { SLOTS } from "./forecast-model.js";

/** Element factory: h("div", {class: "x", onclick: fn, "aria-label": "y"}, child, "text"). */
export function h(tag, attrs = {}, ...children) {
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

export const STYLE = `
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
