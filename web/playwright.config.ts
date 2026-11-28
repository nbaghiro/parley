import { defineConfig, devices } from "@playwright/test";

// Flows run against the dev server on Parley's fixed web port. Browsers are installed with
// `npx playwright install chromium`.
export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: "http://localhost:8030",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "npm run dev",
    url: "http://localhost:8030",
    reuseExistingServer: !process.env.CI,
  },
});
