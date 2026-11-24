// Sirve dist/ con las cabeceras de vercel.json, para probar la CSP real (astro preview no las aplica).
// Uso: node tests/e2e/support/headers-server.mjs <puerto>
import { existsSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";

const app = resolve(import.meta.dirname, "../../..");
const dist = join(app, "dist");
const config = JSON.parse(readFileSync(join(app, "vercel.json"), "utf8"));
const port = Number(process.argv[2] ?? 4322);
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".json": "application/json",
};

/** Convierte el patrón de Vercel "/_astro/(.*)" en una expresión regular anclada. */
const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const toRegExp = (source) => new RegExp(`^${source.split("(.*)").map(escape).join("(.*)")}$`);

createServer((req, res) => {
  let path = decodeURIComponent(new URL(req.url ?? "/", "http://localhost").pathname);
  if (path === "/") path = "/index.html";
  for (const rule of config.headers) {
    if (toRegExp(rule.source).test(path)) for (const h of rule.headers) res.setHeader(h.key, h.value);
  }
  const file = normalize(join(dist, path));
  if (!file.startsWith(dist) || !existsSync(file) || statSync(file).isDirectory()) {
    res.statusCode = 404;
    res.end("no encontrado");
    return;
  }
  res.setHeader("Content-Type", TYPES[extname(file)] ?? "application/octet-stream");
  res.end(readFileSync(file));
}).listen(port, () => console.log(`cabeceras de vercel.json en http://localhost:${port}`));
