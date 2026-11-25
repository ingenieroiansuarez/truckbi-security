import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./own",
  fullyParallel: true,
  workers: 2,
  timeout: 60_000,
  reporter: "list",
  use: { baseURL: "http://localhost:4361" },
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
