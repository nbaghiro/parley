/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "dev" swaps Neon Auth for the API's dev issuer (tests and e2e); "fake-neon" keeps the
      Neon screens but signs in through that issuer (e2e of the production sign-in). */
  readonly VITE_AUTH_PROVIDER?: string;
  /** Neon Auth URL. Development falls back to the parley project's dev branch; a production
      build refuses to sign in unless this is set to another URL (the main branch). */
  readonly VITE_NEON_AUTH_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
