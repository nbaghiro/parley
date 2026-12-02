import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./index.css";
import { App } from "./App";

const root = document.getElementById("root");
if (!root) throw new Error("The #root element is missing from index.html.");

// Dev-only polish trials (src/dev/polish): colour, craft and motion toggles on the real app.
// Left out of the end-to-end runs (VITE_E2E), where it would sit over the page under test.
if (import.meta.env.DEV && !import.meta.env.VITE_E2E) import("./dev/polish/mount").catch(() => undefined);

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
