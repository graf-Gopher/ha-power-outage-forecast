// Static file server for the synthetic harness: serves the repository read-only on 127.0.0.1, GET/HEAD only.
import { createReadStream, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const PORT = Number(process.env.HARNESS_PORT || 4173);
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".css": "text/css" };
// Only the card and the harness are served.
const ALLOWED = ["custom_components/power_outage_forecast/frontend/", "tests/frontend/harness/", "tests/frontend/payload.json"];

function requestPath(url) {
  try {
    return normalize(decodeURIComponent(new URL(url, "http://localhost").pathname)).replace(/^[/\\]+/, "");
  } catch {
    return null; // malformed escape
  }
}

createServer((request, response) => {
  const path = requestPath(request.url);
  if (path === null) {
    response.writeHead(400).end();
    return;
  }
  const file = join(ROOT, path);
  const allowed = ALLOWED.some((prefix) => path.split(sep).join("/").startsWith(prefix));
  if (!["GET", "HEAD"].includes(request.method) || !allowed || !file.startsWith(ROOT + sep)) {
    response.writeHead(404).end();
    return;
  }
  try {
    if (!statSync(file).isFile()) throw new Error("not a file");
  } catch {
    response.writeHead(404).end();
    return;
  }
  response.writeHead(200, { "Content-Type": TYPES[extname(file)] || "application/octet-stream", "Cache-Control": "no-store" });
  createReadStream(file).pipe(response);
}).listen(PORT, "127.0.0.1", () => console.log(`harness on http://127.0.0.1:${PORT}`));
