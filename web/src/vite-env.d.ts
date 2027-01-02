/// <reference types="vite/client" />

interface ImportMetaEnv {
    /** "dev" swaps the API's sign-in routes for its dev issuer (local work and most e2e specs).
      Anything else uses the production sign-in screens. */
    readonly VITE_AUTH_PROVIDER?: string;
}

interface ImportMeta {
    readonly env: ImportMetaEnv;
}

/** Whether this build signs in through the dev adapter (VITE_AUTH_PROVIDER=dev), fixed at build
    time by vite.config.ts's `define` so a production build leaves the adapter out. */
declare const __DEV_AUTH__: boolean;
