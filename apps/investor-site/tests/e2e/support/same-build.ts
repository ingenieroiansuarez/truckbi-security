// globalSetup del E2E: comprueba que los servidores en 4321 y 4322 sirven el dist/ de este árbol.
// Con puertos fijos y reuseExistingServer, un servidor que dejó otra sesión o worktree hacía que el E2E probara
// otro build y diera verde sobre código que no es el del cambio (ADV-0015-03).
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";

const dist = resolve(import.meta.dirname, "../../../dist");

export default async function sameBuild(): Promise<void> {
  const local = readFileSync(join(dist, "index.html"), "utf8");
  for (const origin of ["http://localhost:4321", "http://localhost:4322"]) {
    const served = await (await fetch(`${origin}/`)).text();
    if (served !== local) {
      throw new Error(`${origin} no sirve el dist/ de ${dist}: detén el servidor que quedó abierto y vuelve a correr`);
    }
  }
}
