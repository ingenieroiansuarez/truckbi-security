// Sonda del verificador 4 de PR-0015: mismos proyectos que playwright.config.ts, puertos 4341/4342 propios
// (4321 lo ocupa un servidor de otra sesión), sin webServer ni globalSetup.
import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: true,
  reporter: "list",
  use: { baseURL: "http://localhost:4341" },
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
