/// <reference types="vitest/config" />
import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Parley's fixed local ports: web 8030, API 8031.
const apiTarget = process.env.API_URL ?? "http://localhost:8031";
// The Temporal dev server's UI (docker-compose.yml) serves under /temporal, so it opens at
// http://parley.localhost/temporal as well as on its own port.
const temporalUiTarget = process.env.TEMPORAL_UI_URL ?? "http://localhost:8037";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // VITE_* settings (VITE_NEON_AUTH_URL, VITE_AUTH_PROVIDER) live in the repository's .env with
  // the API's, so one file configures both.
  envDir: "..",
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
  preview: {
    port: 8030,
    strictPort: true,
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    unstubGlobals: true,
  },
});
