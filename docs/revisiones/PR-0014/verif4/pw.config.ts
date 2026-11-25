import { defineConfig, devices } from "@playwright/test";
// Configuración temporal del verificador 4 (PR-0014). Servidores iniciados a mano: astro preview 4341, headers 4342.
export default defineConfig({
  testDir: ".",
  fullyParallel: true,
  workers: 2,
  timeout: 240_000,
  reporter: "list",
  use: { baseURL: "http://localhost:4341" },
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
