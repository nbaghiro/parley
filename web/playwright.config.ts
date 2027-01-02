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
     - "restart" on :8034, after the other two: specs that kill the shared Temporal worker
       (scripts/e2e.sh starts it again), so nothing else is running on it at the time. Specs in
       e2e/restart/. It needs the other two to pass; `--no-deps` runs it on its own.
   - the live suite (E2E_SUITE=live, `make e2e-live`): "live" on :8034 with the dev sign-in,
     against a stack running the real model and People Data Labs (scripts/e2e.sh --live). Specs
     in e2e/live/. Model turns take seconds, so its timeouts are longer, and it runs two specs
     at a time to stay inside the providers' rate limits.

   - the hosted smoke test (E2E_SUITE=hosted, `make hosted-check URL=...`): "hosted" against the
     deployed app at HOSTED_URL, with no local servers. Specs in e2e/hosted/. It signs up a
     throwaway address through Neon Auth's main branch (scripts/hosted_code.py), or the API's
     stand-in with HOSTED_AUTH=stand-in for a local production build. One spec at a time, with
     the live suite's patience: the hosted API runs the real model.

   Only the hosted suite calls Neon. Browsers are installed with `npx playwright install
   chromium`. */

const apiUrl = process.env.E2E_API_URL ?? "http://localhost:8033";
const DEV_WEB = "http://localhost:8034";
const NEON_WEB = "http://localhost:8035";
const live = process.env.E2E_SUITE === "live";
const hosted = process.env.E2E_SUITE === "hosted";
const HOSTED_URL = process.env.HOSTED_URL ?? "";
if (hosted && !/^https?:\/\//.test(HOSTED_URL))
    throw new Error(
        "The hosted check needs HOSTED_URL, such as https://parley-web-ne1w.onrender.com",
    );
const patient = live || hosted;

// Vite allows one dev server per project unless told another one is intended.
const devServer = (port: number, env: Record<string, string>) => ({
    command: `npm run dev -- --port ${String(port)} --bypass-lock`,
    url: `http://localhost:${String(port)}`,
    // A server already on the port would proxy to the dev API or use the wrong auth client.
    reuseExistingServer: false,
    // VITE_E2E leaves out dev-only overlays (src/main.tsx).
    env: { API_URL: apiUrl, VITE_E2E: "1", ...env },
});

export default defineConfig({
    testDir: "e2e",
    outputDir: live ? "test-results/live" : hosted ? "test-results/hosted" : "test-results/app",
    fullyParallel: true,
    // The specs share one API, worker and Temporal server, and many wait on real workflows.
    workers: hosted ? 1 : live ? 2 : 4,
    forbidOnly: !!process.env.CI,
    // No retries: a spec that passes only on a second try fails the run (flake.yml repeats them).
    retries: 0,
    // In CI the HTML report is kept too, and uploaded with the traces when a run fails.
    reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
    // Specs wait on workflows: a sourcing round, a sequence of sends, a reply being read.
    timeout: patient ? 600_000 : 90_000,
    expect: { timeout: patient ? 120_000 : 10_000 },
    use: {
        trace: "retain-on-failure",
    },
    projects: hosted
        ? [
              {
                  name: "hosted",
                  testMatch: "hosted/**/*.spec.ts",
                  use: { ...devices["Desktop Chrome"], baseURL: HOSTED_URL },
              },
          ]
        : live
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
                    testIgnore: ["neon/**", "live/**", "hosted/**", "restart/**"],
                    use: { ...devices["Desktop Chrome"], baseURL: DEV_WEB },
                },
                {
                    name: "neon",
                    testMatch: "neon/**/*.spec.ts",
                    use: { ...devices["Desktop Chrome"], baseURL: NEON_WEB },
                },
                {
                    name: "restart",
                    testMatch: "restart/**/*.spec.ts",
                    dependencies: ["chromium", "neon"],
                    use: { ...devices["Desktop Chrome"], baseURL: DEV_WEB },
                },
            ],
    webServer: hosted
        ? []
        : live
          ? [devServer(8034, { VITE_AUTH_PROVIDER: "dev" })]
          : [
                devServer(8034, { VITE_AUTH_PROVIDER: "dev" }),
                devServer(8035, { VITE_AUTH_PROVIDER: "neon" }),
            ],
});
