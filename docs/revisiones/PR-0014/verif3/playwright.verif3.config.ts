import { defineConfig, devices } from "@playwright/test";
// Copia de playwright.config.ts del verificador 3: puertos 4351/4352 (4321 lo usa otro servidor) y testDir temporal.
// Se quitan AI_AGENT y CLAUDECODE para que astro preview quede en primer plano (ver verificador 2, V-0014-06).
export default defineConfig({
  testDir: process.env.V3_DIR ?? "tests/e2e-v3",
  fullyParallel: true,
  reporter: "list",
  timeout: 120_000,
  expect: { timeout: 20_000 },
  use: { baseURL: "http://localhost:4351" },
  webServer: [
    { command: "pnpm build && env -u AI_AGENT -u CLAUDECODE pnpm exec astro preview --port 4351", url: "http://localhost:4351", reuseExistingServer: false, timeout: 240_000 },
    { command: "node tests/e2e/support/headers-server.mjs 4352", url: "http://localhost:4352", reuseExistingServer: false, timeout: 240_000 },
  ],
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
