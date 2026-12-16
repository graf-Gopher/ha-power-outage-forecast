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

/** Material Design Icons paths (Apache-2.0, the set Home Assistant uses), drawn inline: no font, no CDN. */
export const ICONS = {
  flash: "M7,2V13H10V22L17,10H13L17,2H7Z",
  today: "M7,10H12V15H7M19,19H5V8H19M19,3H18V1H16V3H8V1H6V3H5C3.89,3 3,3.9 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V5A2,2 0 0,0 19,3Z",
  history:
    "M13.5,8H12V13L16.28,15.54L17,14.33L13.5,12.25V8M13,3A9,9 0 0,0 4,12H1L4.96,16.03L9,12H6A7,7 0 0,1 13,5A7,7 0 0,1 20,12A7,7 0 0,1 13,19C11.07,19 9.32,18.21 8.06,16.94L6.64,18.36C8.27,20 10.5,21 13,21A9,9 0 0,0 22,12A9,9 0 0,0 13,3",
  tower:
    "M8.28,5.45L6.5,4.55L7.76,2H16.23L17.5,4.55L15.72,5.44L15,4H9L8.28,5.45M18.62,8H14.09L13.3,5H10.7L9.91,8H5.38L4.1,10.55L5.89,11.44L6.62,10H17.38L18.1,11.45L19.89,10.56L18.62,8M17.77,22H15.7L15.46,21.1L12,15.9L8.53,21.1L8.3,22H6.23L9.12,11H11.19L10.83,12.35L12,14.1L13.16,12.35L12.81,11H14.88L17.77,22M11.4,15L10.5,13.65L9.32,18.13L11.4,15M14.68,18.12L13.5,13.64L12.6,15L14.68,18.12Z",
  clock:
    "M12,20A8,8 0 0,0 20,12A8,8 0 0,0 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20M12,2A10,10 0 0,1 22,12A10,10 0 0,1 12,22C6.47,22 2,17.5 2,12A10,10 0 0,1 12,2M12.5,7V12.25L17,14.92L16.25,16.15L11,13V7H12.5Z",
};

/** Decorative inline SVG icon; screen readers skip it. */
export function icon(name, className = "icon") {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("class", className);
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

export const STYLE = `
  :host {
    --pof-high: var(--error-color, #db4437);
    --pof-variable: var(--warning-color, #ffa600);
    --pof-low: var(--success-color, #43a047);
    --pof-unknown: var(--disabled-color, #9e9e9e);
    --pof-cell: 14px;
    --pof-gap: 2px;
    --pof-divider: var(--divider-color, rgba(127,127,127,.25));
    --pof-surface: var(--secondary-background-color, rgba(127,127,127,.08));
    display: block;
    font-size: 16px;
  }
  @media (pointer: coarse) { :host { --pof-cell: 24px; } }
  ha-card, .card { display: block; padding: 20px; color: var(--primary-text-color, #212121);
    background: var(--ha-card-background, var(--card-background-color, #fff));
    border-radius: var(--ha-card-border-radius, 12px); line-height: 1.4; }
  h2 { font-size: 22px; margin: 0; font-weight: 500; display: flex; align-items: center; gap: 8px; }
  h3 { font-size: 18px; margin: 0 0 12px; font-weight: 500; display: flex; align-items: center; gap: 8px; }
  p { margin: 6px 0; }
  .icon { width: 24px; height: 24px; flex: none; fill: currentColor; }
  h2 .icon { color: var(--pof-variable); }
  h3 .icon { color: var(--primary-color, #03a9f4); }
  .header { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; }
  .chip { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--pof-divider); border-radius: 16px;
    padding: 4px 12px; font-size: 14px; }
  .chip::before { content: ""; width: 8px; height: 8px; border-radius: 50%; background: var(--pof-low); }
  .chip.warn::before { background: var(--pof-variable); }
  .chip.bad::before { background: var(--pof-high); }
  .muted { color: var(--secondary-text-color, #5f5f5f); font-size: 14px; }
  .notice { border-left: 4px solid var(--pof-variable); background: var(--pof-surface); border-radius: 4px; padding: 8px 12px; margin: 8px 0; }
  .notice.bad { border-left-color: var(--pof-high); }
  section.block { border-top: 1px solid var(--pof-divider); margin-top: 20px; padding-top: 20px; }
  .enter section.block { animation: pof-in .35s ease-out both; }
  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
  .stat { display: flex; gap: 12px; align-items: center; padding: 14px 16px; border-radius: 12px; background: var(--pof-surface);
    border-left: 6px solid var(--pof-unknown); transition: border-color .4s ease; }
  .stat.lvl-high { border-left-color: var(--pof-high); }
  .stat.lvl-variable { border-left-color: var(--pof-variable); }
  .stat.lvl-low { border-left-color: var(--pof-low); }
  .stat .icon { width: 32px; height: 32px; color: var(--secondary-text-color, #5f5f5f); }
  .stat.neutral { border-left-color: var(--primary-color, #03a9f4); }
  .stat.neutral .icon { color: var(--primary-color, #03a9f4); }
  .stat.lvl-high .icon { color: var(--pof-high); }
  .stat.lvl-variable .icon { color: var(--pof-variable); }
  .stat.lvl-low .icon { color: var(--pof-low); }
  .stat .label { font-size: 14px; color: var(--secondary-text-color, #5f5f5f); }
  .stat .value { font-size: 24px; font-weight: 600; }
  .toggle { display: inline-flex; margin: 4px 0 12px; border: 1px solid var(--pof-divider); border-radius: 18px; }
  .toggle button:first-child { border-radius: 17px 0 0 17px; }
  .toggle button:last-child { border-radius: 0 17px 17px 0; }
  .toggle button { font: inherit; font-size: 15px; color: inherit; background: none; border: 0; padding: 8px 16px; min-height: 40px; cursor: pointer;
    transition: background-color .2s ease, color .2s ease; }
  .toggle button[aria-pressed="true"] { background: var(--primary-text-color, #212121); color: var(--ha-card-background, var(--card-background-color, #fff));
    font-weight: 600; }
  button:focus-visible, [role="gridcell"]:focus-visible { outline: 3px solid var(--primary-text-color, #212121); outline-offset: 2px; }
  .scroll { overflow-x: auto; padding: 2px; }
  [role="grid"] { display: grid; grid-template-columns: max-content repeat(${SLOTS}, minmax(var(--pof-cell), 1fr)); gap: var(--pof-gap);
    align-items: stretch; min-width: calc(${SLOTS} * (var(--pof-cell) + var(--pof-gap)) + 6em); }
  [role="row"] { display: contents; }
  [role="rowheader"] { position: sticky; left: 0; z-index: 3; padding: 0 8px 0 0; min-width: 5.5em; box-sizing: border-box; font-size: 14px; white-space: nowrap;
    background: var(--ha-card-background, var(--card-background-color, #fff)); display: flex; align-items: center;
    box-shadow: -4px 0 0 var(--ha-card-background, var(--card-background-color, #fff)); }
  [role="columnheader"].corner { position: sticky; left: 0; z-index: 3; background: var(--ha-card-background, var(--card-background-color, #fff));
    box-shadow: -4px 0 0 var(--ha-card-background, var(--card-background-color, #fff)); }
  [role="rowheader"].today { font-weight: 700; text-decoration: underline 2px; text-underline-offset: 3px; }
  [role="columnheader"] { position: relative; min-width: 0; height: 1.4em; font-size: 14px; color: var(--secondary-text-color, #5f5f5f); }
  [role="columnheader"] span { position: absolute; left: 0; white-space: nowrap; }
  [role="gridcell"] { min-height: var(--pof-cell); cursor: pointer; border-radius: 3px; transition: transform .15s ease, background-color .3s ease; }
  @media (hover: hover) { [role="gridcell"]:hover { transform: scale(1.25); z-index: 2; } }
  [role="gridcell"][aria-selected="true"] { outline: 2px solid var(--primary-text-color, #212121); outline-offset: 0; }
  [role="gridcell"].now { box-shadow: 0 0 0 2px var(--primary-text-color, #212121); animation: pof-pulse 2s ease-in-out infinite; z-index: 1; }
  .c-high, .s-scheduled_off { background: var(--pof-high); }
  .c-variable, .s-possible_off { background: var(--pof-variable); }
  .c-low, .s-scheduled_on { background: var(--pof-low); }
  .c-unknown, .s-unknown { background: var(--pof-unknown); }
  .legend { display: flex; flex-wrap: wrap; gap: 8px 16px; margin: 12px 0 4px; font-size: 14px; }
  .legend span.sw { display: inline-block; width: 16px; height: 16px; border-radius: 4px; vertical-align: middle; margin-right: 6px; }
  .hint { min-height: 1.5em; margin: 8px 0 0; font-size: 15px; }
  @keyframes pof-pulse { 50% { opacity: .55; } }
  @keyframes pof-in { from { opacity: 0; transform: translateY(6px); } }
  @media (prefers-reduced-motion: reduce) {
    *, *::before { animation: none !important; transition: none !important; }
    [role="gridcell"]:hover { transform: none; }
  }
`;
