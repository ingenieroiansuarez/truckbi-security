import { defineConfig, devices } from "@playwright/test";
// Config del adversario: puerto propio (4331) y sin reutilizar servidores ajenos.
export default defineConfig({
  testDir: "tests/e2e",
  reporter: "list",
  use: { baseURL: "http://localhost:4331" },
  webServer: [{ command: "npx astro preview --port 4331", url: "http://localhost:4331", reuseExistingServer: true, timeout: 180_000 }],
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
