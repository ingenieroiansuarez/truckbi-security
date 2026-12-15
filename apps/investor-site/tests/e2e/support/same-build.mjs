// globalSetup del E2E: comprueba que los servidores en 4321 y 4322 sirven el dist/ de este árbol.
// Con puertos fijos y reuseExistingServer, un servidor que dejó otra sesión o worktree hacía que el E2E probara
// otro build y diera verde sobre código que no es el del cambio (ADV-0015-03). Compara todas las páginas del
// build, no solo la portada: un build ajeno puede diferir solo en /documentos/* (V1-0015-02).
// Es .mjs, como los demás scripts de Node del sitio: astro check no tiene los tipos de Node (V1-0015-01).
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const dist = fileURLToPath(new URL("../../../dist", import.meta.url));

/** Rutas de las páginas del build: dist/index.html → "/", dist/documentos/x/index.html → "/documentos/x/". */
function pages(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name);
    if (e.isDirectory()) return pages(p);
    return e.name.endsWith(".html") ? [p] : [];
  });
}

function route(file) {
  const rel = relative(dist, file).split(sep).join("/");
  if (rel === "index.html") return "/";
  if (rel.endsWith("/index.html")) return `/${rel.slice(0, -"index.html".length)}`;
  return `/${rel}`;
}

export default async function sameBuild() {
  const files = pages(dist);
  if (files.length === 0) throw new Error(`${dist} no tiene páginas: corre pnpm build`);
  for (const origin of ["http://localhost:4321", "http://localhost:4322"]) {
    for (const file of files) {
      const path = route(file);
      const served = await (await fetch(`${origin}${path}`)).text();
      if (served !== readFileSync(file, "utf8")) {
        throw new Error(`${origin}${path} no sirve el dist/ de ${dist}: detén el servidor que quedó abierto y vuelve a correr`);
      }
    }
  }
}
