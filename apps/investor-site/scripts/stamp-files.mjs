// Lee las fuentes de los documentos (STAMP_PATHS: archivos o carpetas). Lo usan build-pdfs.mjs y el test de frescura.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

/** @param {string} app raíz de la app @param {readonly string[]} dirs @returns {{path: string, text: string}[]} */
export function readStampFiles(app, dirs) {
  const out = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const full = join(dir, name);
      if (statSync(full).isDirectory()) walk(full);
      else out.push({ path: relative(app, full).replaceAll("\\", "/"), text: readFileSync(full, "utf8") });
    }
  };
  for (const d of dirs) {
    const full = join(app, d);
    if (statSync(full).isDirectory()) walk(full);
    else out.push({ path: d, text: readFileSync(full, "utf8") });
  }
  return out;
}
