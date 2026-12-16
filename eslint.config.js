// ESLint for the card sources (browser modules) and its Playwright tests (Node).
import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["node_modules/", "test-results/", "playwright-report/", "coverage/", ".venv/"] },
  js.configs.recommended,
  {
    files: ["custom_components/power_outage_forecast/frontend/**/*.js", "tests/frontend/harness/**/*.js"],
    languageOptions: { ecmaVersion: 2024, sourceType: "module", globals: { ...globals.browser } },
    rules: {
      eqeqeq: "error",
      "no-implied-eval": "error",
      "no-new-func": "error",
      "no-restricted-properties": [
        "error",
        { property: "innerHTML", message: "Build DOM nodes with textContent; values come from Home Assistant." },
        { property: "outerHTML", message: "Build DOM nodes with textContent." },
        { property: "insertAdjacentHTML", message: "Build DOM nodes with textContent." },
      ],
    },
  },
  {
    files: ["tests/frontend/*.js", "*.config.js"],
    languageOptions: { ecmaVersion: 2024, sourceType: "module", globals: { ...globals.node, ...globals.browser } },
    rules: { eqeqeq: "error" },
  },
];
