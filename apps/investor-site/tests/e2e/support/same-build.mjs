// globalSetup del E2E: comprueba que los servidores en 4321 y 4322 sirven el dist/ de este árbol.
// Con puertos fijos y reuseExistingServer, un servidor que dejó otra sesión o worktree hacía que el E2E probara
// otro build y diera verde sobre código que no es el del cambio (ADV-0015-03). Compara todas las páginas del
// build, no solo la portada: un build ajeno puede diferir solo en /documentos/* (V1-0015-02).
// En 4322 compara además las cabeceras con las reglas de vercel.json leído ahora: headers-server.mjs lo lee solo al
// arrancar y uno reutilizado servía la CSP vieja (V2-0015-01). También aborta si 4322 manda una cabecera de
// seguridad que el vercel.json actual ya no declara para esa ruta (V3-0015-03). Revisa también las cabeceras de un
// archivo de dist/_astro/, cuya regla de vercel.json no coincide con ninguna página (V4-0015-03).
// Es .mjs, como los demás scripts de Node del sitio: astro check no tiene los tipos de Node (V1-0015-01).
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const app = fileURLToPath(new URL("../../..", import.meta.url));
const dist = join(app, "dist");

/** Cabeceras que vercel.json manda para una ruta, con la misma regla de coincidencia que headers-server.mjs. */
function expectedHeaders(path) {
  const config = JSON.parse(readFileSync(join(app, "vercel.json"), "utf8"));
  const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const toRegExp = (source) => new RegExp(`^${source.split("(.*)").map(escape).join("(.*)")}$`);
  const target = path === "/" ? "/index.html" : path;
  const out = new Map();
  const rules = config.headers ?? [];
  if (!Array.isArray(rules)) throw new Error('vercel.json: "headers" no es una lista');
  for (const rule of rules) {
    if (toRegExp(rule.source).test(target)) for (const h of rule.headers ?? []) out.set(h.key.toLowerCase(), h.value);
  }
  return out;
}

/** Rutas de las páginas del build: dist/index.html → "/", dist/documentos/x/index.html → "/documentos/x/". */
function pages(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name);
    if (e.isDirectory()) return pages(p);
    return e.name.endsWith(".html") ? [p] : [];
  });
}

/** Un archivo de dist/_astro/, para comprobar la regla de cabeceras que no es de páginas. */
function asset() {
  const dir = join(dist, "_astro");
  const name = readdirSync(dir, { withFileTypes: true }).find((e) => e.isFile())?.name;
  if (!name) throw new Error(`${dir} no tiene archivos: corre pnpm build`);
  return `/_astro/${name}`;
}

function route(file) {
  const rel = relative(dist, file).split(sep).join("/");
  if (rel === "index.html") return "/";
  if (rel.endsWith("/index.html")) return `/${rel.slice(0, -"index.html".length)}`;
  return `/${rel}`;
}

/** Cabeceras de seguridad que headers-server.mjs puede mandar: si llega una que vercel.json no declara, es vieja. */
const SECURITY = ["content-security-policy", "strict-transport-security", "x-content-type-options", "x-frame-options", "referrer-policy", "permissions-policy", "cross-origin-opener-policy", "cross-origin-embedder-policy", "cross-origin-resource-policy", "cache-control"];

export default async function sameBuild() {
  const files = pages(dist);
  if (files.length === 0) throw new Error(`${dist} no tiene páginas: corre pnpm build`);
  const extra = asset();
  for (const origin of ["http://localhost:4321", "http://localhost:4322"]) {
    for (const file of files) {
      const path = route(file);
      const res = await fetch(`${origin}${path}`);
      // Un estado distinto de 200 (headers-server.mjs responde 500 si no puede leer vercel.json) se informa tal
      // cual, antes de comparar con dist/ (V6-0015-03).
      if (res.status !== 200) throw new Error(`${origin}${path} respondió ${res.status}: ${(await res.text()).slice(0, 200)}`);
      if ((await res.text()) !== readFileSync(file, "utf8")) {
        throw new Error(`${origin}${path} no sirve el dist/ de ${dist}: detén el servidor que quedó abierto y vuelve a correr`);
      }
      if (origin.endsWith(":4322")) {
        checkHeaders(origin, path, res);
      }
    }
  }
  const res = await fetch(`http://localhost:4322${extra}`);
  if (!res.ok) throw new Error(`http://localhost:4322${extra} respondió ${res.status}: reinicia headers-server.mjs y vuelve a correr`);
  checkHeaders("http://localhost:4322", extra, res);
}

/** Aborta si 4322 no manda para `path` exactamente las cabeceras de seguridad del vercel.json actual. */
function checkHeaders(origin, path, res) {
  const expected = expectedHeaders(path);
  for (const [key, value] of expected) {
    if (res.headers.get(key) !== value) {
      throw new Error(`${origin}${path} no sirve la cabecera ${key} del vercel.json actual: reinicia headers-server.mjs y vuelve a correr`);
    }
  }
  for (const key of SECURITY) {
    if (!expected.has(key) && res.headers.has(key)) {
      throw new Error(`${origin}${path} manda la cabecera ${key}, que el vercel.json actual no declara: reinicia headers-server.mjs y vuelve a correr`);
    }
  }
}
