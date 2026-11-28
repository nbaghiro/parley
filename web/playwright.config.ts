import { defineConfig, devices } from "@playwright/test";

/* End-to-end specs run against the real stack that scripts/e2e.sh (make e2e) starts: the API on
   :8033 with the dev issuer against a fresh parley_e2e_test database, and the worker. Playwright
   starts two copies of the web app, both with their /api proxy pointed at that API (API_URL):

   - "chromium" on :8030 with VITE_AUTH_PROVIDER=dev, the demo-account sign-in every other spec
     uses to reach the product;
   - "neon" on :8034 with VITE_AUTH_PROVIDER=fake-neon, which renders the production sign-in
     screens (email and a one-time code, or Google) over a stand-in for Neon Auth
     (src/lib/auth/fakeNeon.ts). Its specs live in e2e/neon/;
   - "neon-sdk" on :8035 with the real Neon Auth adapter and SDK (src/lib/auth/neon.ts), pointed
     at an address that only exists inside the specs, where e2e/neon-sdk/neonAuth.ts answers the
     SDK's requests the way Neon Auth does. Its specs live in e2e/neon-sdk/.

   Nothing calls Neon.

   Browsers are installed with `npx playwright install chromium`. */

const apiUrl = process.env.E2E_API_URL ?? "http://localhost:8033";
const DEV_WEB = "http://localhost:8030";
const NEON_WEB = "http://localhost:8034";
const NEON_SDK_WEB = "http://localhost:8035";
/** NEON_AUTH_URL in e2e/neon-sdk/neonAuth.ts. */
const STAND_IN_NEON_AUTH_URL = "https://auth.parley-e2e.test/neondb/auth";

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      testIgnore: ["neon/**", "neon-sdk/**"],
      use: { ...devices["Desktop Chrome"], baseURL: DEV_WEB },
    },
    {
      name: "neon",
      testMatch: "neon/**/*.spec.ts",
      use: { ...devices["Desktop Chrome"], baseURL: NEON_WEB },
    },
    {
      name: "neon-sdk",
      testMatch: "neon-sdk/**/*.spec.ts",
      use: { ...devices["Desktop Chrome"], baseURL: NEON_SDK_WEB },
    },
  ],
  // A dev server already on either port would proxy to the dev API or use the wrong auth client,
  // so neither is ever reused.
  webServer: [
    {
      command: "npm run dev",
      url: DEV_WEB,
      reuseExistingServer: false,
      env: { VITE_AUTH_PROVIDER: "dev", API_URL: apiUrl },
    },
    {
      // Vite allows one dev server per project unless told the second one is intended.
      command: "npm run dev -- --port 8034 --bypass-lock",
      url: NEON_WEB,
      reuseExistingServer: false,
      env: { VITE_AUTH_PROVIDER: "fake-neon", API_URL: apiUrl },
    },
    {
      command: "npm run dev -- --port 8035 --bypass-lock",
      url: NEON_SDK_WEB,
      reuseExistingServer: false,
      env: { VITE_AUTH_PROVIDER: "neon", VITE_NEON_AUTH_URL: STAND_IN_NEON_AUTH_URL, API_URL: apiUrl },
    },
  ],
});
