/**
 * Huella de las fuentes de los documentos PDF. scripts/build-pdfs.mjs la guarda junto a los PDF y un test la
 * recalcula: si alguien cambia una cifra y no regenera los PDF, el test falla en vez de dejar un documento viejo.
 * Detecta cambios, no protege contra nadie: por eso basta un hash no criptográfico (cyrb53), sin dependencias.
 */

export interface SourceFile {
  /** Ruta relativa a la app, con barras normales. */
  readonly path: string;
  readonly text: string;
}

/** Archivos y carpetas que alimentan los documentos. */
export const STAMP_PATHS = ["src/data", "src/lib/format.ts", "src/components/doc", "src/pages/documentos", "src/layouts/DocLayout.astro", "scripts/build-pdfs.mjs"] as const;

/** cyrb53 de un texto: 53 bits, en hexadecimal de 14 dígitos. */
export function cyrb53(text: string, seed = 0): string {
  let h1 = 0xdeadbeef ^ seed;
  let h2 = 0x41c6ce57 ^ seed;
  for (let i = 0; i < text.length; i++) {
    const ch = text.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(16).padStart(14, "0");
}

/** Huella de las fuentes, en orden de ruta y con fin de línea normalizado, para que no dependa del sistema. */
export function stampOf(files: readonly SourceFile[]): string {
  const sorted = [...files].sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
  return cyrb53(sorted.map((f) => `${f.path.replaceAll("\\", "/")}\u0000${f.text.replaceAll("\r\n", "\n")}`).join("\u0001"));
}
