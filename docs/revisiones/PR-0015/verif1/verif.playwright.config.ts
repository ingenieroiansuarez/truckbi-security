import { defineConfig, devices } from "@playwright/test";
// Config del verificador V1-0015: puertos propios (4351/4352), sin webServer ni reutilización.
export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: true,
  reporter: "list",
  timeout: 30_000,
  use: { baseURL: "http://localhost:4351" },
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
