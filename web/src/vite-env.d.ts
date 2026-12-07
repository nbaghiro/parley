/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "dev" swaps the API's sign-in routes for its dev issuer (local work and most e2e specs).
      Anything else uses the production sign-in screens. */
  readonly VITE_AUTH_PROVIDER?: string;
  /** Contact addresses on the public pages. Without them the pages use support@ and privacy@
      on the host the site is served from. */
  readonly VITE_SUPPORT_EMAIL?: string;
  readonly VITE_PRIVACY_EMAIL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
