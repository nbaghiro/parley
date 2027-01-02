/// <reference types="vitest/config" />
import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// Parley's fixed local ports: web 8030, API 8031.
const apiTarget = process.env.API_URL ?? "http://localhost:8031";
// The Temporal dev server's UI (docker-compose.yml) serves under /temporal, so it opens at
// http://parley.localhost/temporal as well as on its own port.
const temporalUiTarget = process.env.TEMPORAL_UI_URL ?? "http://localhost:8037";

// VITE_* settings (VITE_AUTH_PROVIDER) live in the repository's .env with the API's, so one file
// configures both. PARLEY_ENV_DIR points elsewhere: make image-check builds from an empty
// folder, as Render does, so a developer's .env can't leak into the bundle it checks.
const envDir = process.env.PARLEY_ENV_DIR ?? fileURLToPath(new URL("..", import.meta.url));

export default defineConfig(({ mode }) => ({
    plugins: [react(), tailwindcss()],
    envDir,
    define: {
        // Which auth client src/lib/auth/client.ts builds, settled here so the bundler can drop the
        // dev adapter from builds that don't use it.
        __DEV_AUTH__: JSON.stringify(
            loadEnv(mode, envDir, "VITE_").VITE_AUTH_PROVIDER?.trim().toLowerCase() === "dev",
        ),
    },
    resolve: {
        alias: {
            "@": fileURLToPath(new URL("./src", import.meta.url)),
        },
    },
    server: {
        port: 8030,
        strictPort: true,
        proxy: {
            "/api": { target: apiTarget, changeOrigin: false },
            "/u/": { target: apiTarget, changeOrigin: false },
            "/temporal": { target: temporalUiTarget, changeOrigin: true, ws: true },
        },
    },
    build: {
        // Fonts stay files under /assets rather than data: URLs in the CSS, so render.yaml's
        // font-src can stay 'self' (scripts/csp_check.py holds this).
        assetsInlineLimit: (file) => (/\.woff2?$/.test(file) ? false : undefined),
    },
    preview: {
        port: 8030,
        strictPort: true,
    },
    test: {
        environment: "jsdom",
        include: ["src/**/*.test.{ts,tsx}"],
        setupFiles: ["src/test/setup.ts"],
        restoreMocks: true,
        unstubGlobals: true,
        // Room for a few findBy waits (3 s each, src/test/setup.ts) on a busy machine.
        testTimeout: 15_000,
        // `npm run coverage` (make test-web). Every source file counts, loaded by a test or not, so
        // a module no test touches shows as 0% rather than dropping out of the total. The floors
        // count the e2e specs too, so they're held after an e2e run, on this report with the
        // browser's added (scripts/coverage.mjs, make coverage-web), not here.
        coverage: {
            provider: "v8",
            include: ["src/**/*.{ts,tsx}"],
            exclude: ["src/**/*.test.{ts,tsx}", "src/**/*.d.ts", "src/test/**"],
            reporter: ["text-summary", "json"],
        },
    },
}));
