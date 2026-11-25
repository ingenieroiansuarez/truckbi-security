import { defineConfig, devices } from "@playwright/test";

// Config del adversario 5 (ADV-0014-110+): sirve dist/ con headers-server.mjs en 4381, sin webServer.
export default defineConfig({
  testDir: "..",
  testMatch: ["e2e/nav.spec.ts", "e2e/y5000.spec.ts", "adv5/*.spec.ts"],
  fullyParallel: true,
  reporter: "list",
  use: { baseURL: "http://localhost:4381" },
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
