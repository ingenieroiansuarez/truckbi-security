import { defineConfig, devices } from "@playwright/test";
// E2E del autor (copia de tests/e2e, puerto de cabeceras 4342) contra servidores del adversario en 4341/4342.
export default defineConfig({
  testDir: "author",
  workers: 2,
  timeout: 180_000,
  reporter: "list",
  use: { baseURL: "http://localhost:4341" },
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
