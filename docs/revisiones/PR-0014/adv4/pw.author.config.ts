import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./author-e2e",
  fullyParallel: true,
  reporter: "list",
  use: { baseURL: "http://localhost:4351" },
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
