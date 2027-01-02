import { StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";

import "./index.css";
import "./screens/marketing/site.css";
import { App } from "./App";
import { reloadForNewDeploy } from "./lib/router";

window.addEventListener("vite:preloadError", (event) => {
    reloadForNewDeploy(event);
});

const root = document.getElementById("root");
if (!root) throw new Error("The #root element is missing from index.html.");

createRoot(root).render(
    <StrictMode>
        <Suspense fallback={null}>
            <App />
        </Suspense>
    </StrictMode>,
);
