/* Mounts the polish switcher in its own root beside the app, in development only. */

import { createRoot } from "react-dom/client";

import { Polish } from "./Polish";

const host = document.createElement("div");
host.id = "polish";
document.body.append(host);
createRoot(host).render(<Polish />);
