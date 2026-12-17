// Sirve dist/ con las cabeceras de vercel.json, para probar la CSP real (astro preview no las aplica).
// Uso: node tests/e2e/support/headers-server.mjs <puerto>
import { existsSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";

const app = resolve(import.meta.dirname, "../../..");
const dist = join(app, "dist");
// vercel.json se lee en cada petición: un servidor que quedó abierto sirve siempre las cabeceras del árbol actual
// (V2-0015-01, V3-0015-03).
const readConfig = () => JSON.parse(readFileSync(join(app, "vercel.json"), "utf8"));
const port = Number(process.argv[2] ?? 4322);
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".json": "application/json",
  ".pdf": "application/pdf",
};

/** Convierte el patrón de Vercel "/_astro/(.*)" en una expresión regular anclada. */
const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const toRegExp = (source) => new RegExp(`^${source.split("(.*)").map(escape).join("(.*)")}$`);

createServer((req, res) => {
  let path = decodeURIComponent(new URL(req.url ?? "/", "http://localhost").pathname);
  if (path === "/") path = "/index.html";
  // Un vercel.json a medio guardar no tumba el servidor: responde 500 con la causa (V4-0015-02). Uno válido sin
  // "headers", o con una regla sin "headers", no manda cabeceras (V5-0015-03). Una regla mal formada también
  // responde 500 con la causa (V6-0015-03).
  try {
    const rules = readConfig().headers ?? [];
    if (!Array.isArray(rules)) throw new Error('"headers" no es una lista');
    const out = [];
    for (const rule of rules) {
      if (typeof rule?.source !== "string") throw new Error('una regla no tiene "source" de texto');
      const list = rule.headers ?? [];
      if (!Array.isArray(list)) throw new Error(`"headers" de ${rule.source} no es una lista`);
      for (const h of list) {
        if (typeof h?.key !== "string" || typeof h?.value !== "string") throw new Error(`una cabecera de ${rule.source} no tiene "key" y "value" de texto`);
      }
      if (toRegExp(rule.source).test(path)) out.push(...list);
    }
    for (const h of out) res.setHeader(h.key, h.value);
  } catch (err) {
    res.statusCode = 500;
    res.end(`vercel.json no se puede leer: ${err instanceof Error ? err.message : String(err)}`);
    return;
  }
  let file = normalize(join(dist, path));
  // cleanUrls de Vercel: /documentos/roadmap sirve /documentos/roadmap/index.html.
  if (existsSync(file) && statSync(file).isDirectory() && existsSync(join(file, "index.html"))) file = join(file, "index.html");
  if (!file.startsWith(dist) || !existsSync(file) || statSync(file).isDirectory()) {
    res.statusCode = 404;
    res.end("no encontrado");
    return;
  }
  res.setHeader("Content-Type", TYPES[extname(file)] ?? "application/octet-stream");
  res.end(readFileSync(file));
}).listen(port, () => console.log(`cabeceras de vercel.json en http://localhost:${port}`));
