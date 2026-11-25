import { defineConfig, devices } from "@playwright/test";
// Copia de playwright.config.ts con puertos 4341/4342 (adversario 3, PR-0014).
export default defineConfig({
  testDir: ".",
  fullyParallel: false,
  workers: 1,
  timeout: 180_000,
  reporter: "list",
  use: { baseURL: "http://localhost:4341" },
  // Servidores iniciados a mano por el adversario: astro preview --port 4341 y headers-server.mjs 4342.
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
