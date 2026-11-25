import { defineConfig, devices } from "@playwright/test";
export default defineConfig({ testDir: ".", reporter: "list", projects: [{ name: "escritorio", use: { ...devices["Desktop Chrome"] } }] });
