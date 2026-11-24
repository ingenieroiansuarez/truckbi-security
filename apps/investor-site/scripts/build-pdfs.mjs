// Genera los PDF de /documentos/ a partir del build y guarda la huella de sus fuentes.
// Uso (desde apps/investor-site): pnpm docs:pdf  — compila, imprime y deja los PDF en public/documentos/.
// Los PDF se versionan: Vercel no tiene Chromium en el build. tests/artifacts/pdf-freshness.test.ts falla si las
// fuentes cambiaron y no se volvieron a generar, o si un PDF no es el que se generó con esa huella.
import { spawn } from "node:child_process";
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { chromium } from "@playwright/test";
import { DOCUMENTS } from "../src/data/documents.ts";
import { STAMP_PATHS, cyrb53, stampOf } from "../src/lib/doc-stamp.ts";
import { readStampFiles } from "./stamp-files.mjs";

const app = resolve(import.meta.dirname, "..");
const out = join(app, "public", "documentos");
const port = Number(process.env.PDF_PORT ?? 4620);
mkdirSync(out, { recursive: true });

const server = spawn(process.execPath, [join(app, "tests/e2e/support/headers-server.mjs"), String(port)], { stdio: "inherit" });
await new Promise((r) => setTimeout(r, 800));
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  for (const doc of DOCUMENTS) {
    await page.goto(`http://localhost:${port}/documentos/${doc.slug}`, { waitUntil: "networkidle" });
    await page.evaluate(() => document.fonts.ready);
    const file = join(out, `${doc.slug}.pdf`);
    await page.pdf({
      path: file,
      format: "A4",
      printBackground: true,
      preferCSSPageSize: true,
      tagged: true,
      outline: true,
      displayHeaderFooter: true,
      headerTemplate: "<span></span>",
      footerTemplate: `<div style="width:100%;font:8px Arial,sans-serif;color:#4a5070;padding:0 16mm;display:flex;justify-content:space-between"><span>TruckBI Guardian · ${doc.title}</span><span><span class="pageNumber"></span> de <span class="totalPages"></span></span></div>`,
    });
    copyFileSync(file, join(app, "dist", "documentos", `${doc.slug}.pdf`));
    console.log(`PDF: ${file}`);
  }
} finally {
  await browser.close();
  server.kill();
}
const stamp = stampOf(readStampFiles(app, STAMP_PATHS));
const pdfs = Object.fromEntries(DOCUMENTS.map((d) => [d.slug, cyrb53(readFileSync(join(out, `${d.slug}.pdf`)).toString("base64"))]));
writeFileSync(join(out, "stamp.json"), `${JSON.stringify({ stamp, documents: DOCUMENTS.map((d) => d.slug), pdfs }, null, 2)}\n`);
console.log(`Huella de las fuentes: ${stamp}`);
