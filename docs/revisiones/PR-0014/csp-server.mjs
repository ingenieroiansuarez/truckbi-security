// Sirve dist/ con las cabeceras de vercel.json (solo la regla "/(.*)" y "/_astro/(.*)").
import { createServer } from "node:http";
import { readFileSync, existsSync, statSync } from "node:fs";
import { join, extname } from "node:path";
const root = process.argv[2];
const cfg = JSON.parse(readFileSync(join(root, "..", "vercel.json"), "utf8"));
const types = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml" };
createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, "http://x").pathname);
  if (p === "/") p = "/index.html";
  const f = join(root, p);
  for (const rule of cfg.headers) {
    const re = new RegExp("^" + rule.source.replace("(.*)", "(.*)") + "$");
    if (re.test(p)) for (const h of rule.headers) res.setHeader(h.key, h.value);
  }
  if (!existsSync(f) || statSync(f).isDirectory()) { res.statusCode = 404; return res.end("nf"); }
  res.setHeader("Content-Type", types[extname(f)] ?? "application/octet-stream");
  res.end(readFileSync(f));
}).listen(4322, () => console.log("csp server 4322"));
