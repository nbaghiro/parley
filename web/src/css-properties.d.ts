/* The CSS custom properties the app sets from inline styles, so they type-check without a cast. */

import "react";

declare module "react" {
    interface CSSProperties {
        /** An avatar's hue (ui/Avatar.tsx, the home page's roles band). */
        "--h"?: number;
        /** How long a stepper's progress line takes to fill. */
        "--run"?: string;
        /** A row's entrance delay. */
        "--d"?: string;
    }
}
