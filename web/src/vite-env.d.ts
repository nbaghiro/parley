/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "dev" swaps the API's sign-in routes for its dev issuer (local work and most e2e specs).
      Anything else uses the production sign-in screens. */
  readonly VITE_AUTH_PROVIDER?: string;
  /** Contact addresses on the public pages. Without them the pages use support@ and privacy@
      on the host the site is served from. */
  readonly VITE_SUPPORT_EMAIL?: string;
  readonly VITE_PRIVACY_EMAIL?: string;
  /** "true" opens self-serve sign-up. Otherwise sign-up is invite-only: /signup goes to the
      request-an-invite form and the site's buttons ask for an invite. */
  readonly VITE_OPEN_SIGNUP?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

/** Whether this build signs in through the dev adapter (VITE_AUTH_PROVIDER=dev), fixed at build
    time by vite.config.ts's `define` so a production build leaves the adapter out. */
declare const __DEV_AUTH__: boolean;
