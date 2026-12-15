// Sonda del verificador 5 (PR-0015): compara, para cada [data-count] del build, el texto que escribe count-clock.ts
// como estado de t = 0 con figureAt(parseFigure(texto), 0) de la página. Uso, desde apps/investor-site:
// node --experimental-strip-types ../../docs/revisiones/PR-0015/verif5/support/v5-zero-check.mts
import { readFileSync } from "node:fs";
import { figureAt, parseFigure } from "../../../../../apps/investor-site/src/lib/figures.ts";

const html = readFileSync("dist/index.html", "utf8");
const texts = [...html.matchAll(/<span data-count[^>]*>([^<]*)<\/span>/g)].map((m) => m[1].replace(/&nbsp;/g, " "));
const zeroOf = (text: string) => text.replace(/\d[\d.]*(,\d+)?/, (_m: string, dec?: string) => `0${dec ? `,${"0".repeat(dec.length - 1)}` : ""}`);
let bad = 0;
for (const t of texts) {
  const parts = parseFigure(t);
  const page = parts ? figureAt(parts, 0) : "(sin número: la página no la cuenta)";
  const test = zeroOf(t);
  const ok = page === test;
  if (!ok) bad++;
  console.log(`${ok ? "igual " : "DISTINTO"} ${JSON.stringify(t)} -> test ${JSON.stringify(test)} página ${JSON.stringify(page)}`);
}
console.log(`${texts.length} cifras, ${bad} distintas`);
