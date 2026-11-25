import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./adv4-orig",
  fullyParallel: true,
  workers: 3,
  reporter: "list",
  use: { baseURL: "http://localhost:4361" },
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
