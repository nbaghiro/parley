import { defineConfig, devices } from "@playwright/test";

/* End-to-end specs run against the real stack that scripts/e2e.sh (make e2e) starts: Postgres,
   the Temporal dev server, the API on :8033 with the dev issuer and the sign-in stand-in against
   a fresh parley_e2e_test database, and the Temporal worker, with FakeLLM, fake providers and
   TIME_SCALE so a sequence day lasts seconds. Playwright starts the web app with its /api proxy
   pointed at that API (API_URL). The ports leave a dev stack (:8030, :8031) running alongside.

   - the app suite (default):
     - "chromium" on :8034 with VITE_AUTH_PROVIDER=dev, the demo-account sign-in every product
       spec uses;
     - "neon" on :8035 with the production sign-in screens and client (src/lib/auth/neon.ts),
       which call the API's /api/auth routes. The API runs them against its stand-in for Neon
       Auth (AUTH_STAND_IN=true, api/app/identity.py): every code is 000000 and Google is a page
       the API serves with Approve and Cancel. Specs in e2e/neon/.
   - the live suite (E2E_SUITE=live, `make e2e-live`): "live" on :8034 with the dev sign-in,
     against a stack running the real model and People Data Labs (scripts/e2e.sh --live). Specs
     in e2e/live/. Model turns take seconds, so its timeouts are longer, and it runs two specs
     at a time to stay inside the providers' rate limits.

   Nothing calls Neon. Browsers are installed with `npx playwright install chromium`. */

const apiUrl = process.env.E2E_API_URL ?? "http://localhost:8033";
const DEV_WEB = "http://localhost:8034";
const NEON_WEB = "http://localhost:8035";
const live = process.env.E2E_SUITE === "live";

// Vite allows one dev server per project unless told another one is intended.
const devServer = (port: number, env: Record<string, string>) => ({
  command: `npm run dev -- --port ${port} --bypass-lock`,
  url: `http://localhost:${port}`,
  // A server already on the port would proxy to the dev API or use the wrong auth client.
  reuseExistingServer: false,
  // VITE_E2E leaves out dev-only overlays (src/main.tsx).
  env: { API_URL: apiUrl, VITE_E2E: "1", ...env },
});

export default defineConfig({
  testDir: "e2e",
  outputDir: live ? "test-results/live" : "test-results/app",
  fullyParallel: true,
  // The specs share one API, worker and Temporal server, and many wait on real workflows.
  workers: live ? 2 : 4,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI && !live ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  // Specs wait on workflows: a sourcing round, a sequence of sends, a reply being read.
  timeout: live ? 600_000 : 90_000,
  expect: { timeout: live ? 120_000 : 10_000 },
  use: {
    trace: "retain-on-failure",
  },
  projects: live
    ? [
        {
          name: "live",
          testMatch: "live/**/*.spec.ts",
          use: { ...devices["Desktop Chrome"], baseURL: DEV_WEB },
        },
      ]
    : [
        {
          name: "chromium",
          testIgnore: ["neon/**", "live/**"],
          use: { ...devices["Desktop Chrome"], baseURL: DEV_WEB },
        },
        {
          name: "neon",
          testMatch: "neon/**/*.spec.ts",
          use: { ...devices["Desktop Chrome"], baseURL: NEON_WEB },
        },
      ],
  webServer: live
    ? [devServer(8034, { VITE_AUTH_PROVIDER: "dev" })]
    : [devServer(8034, { VITE_AUTH_PROVIDER: "dev" }), devServer(8035, { VITE_AUTH_PROVIDER: "neon" })],
});
