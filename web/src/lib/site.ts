/* Facts the public pages share: who runs Parley, how to reach us, the plan's price and the date
   the legal pages took effect. The domain isn't chosen yet, so the contact addresses come from
   the build's environment (VITE_SUPPORT_EMAIL, VITE_PRIVACY_EMAIL) and otherwise follow the
   host the site is served from. */

export const COMPANY = {
  legalName: "GalleoApp, Inc.",
  location: "Vancouver, British Columbia, Canada",
  governingLaw: "the Province of British Columbia and the federal laws of Canada that apply there",
};

function hostAddress(local: string): string {
  const host = typeof window === "undefined" ? "localhost" : window.location.hostname.replace(/^www\./, "");
  return `${local}@${host}`;
}

export const SUPPORT_EMAIL = import.meta.env.VITE_SUPPORT_EMAIL || hostAddress("support");
export const PRIVACY_EMAIL = import.meta.env.VITE_PRIVACY_EMAIL || hostAddress("privacy");

export const PLAN = {
  name: "Parley",
  monthly: 99,
  annual: 990,
  currency: "USD",
  trialDays: 14,
};

/* When the Privacy Policy and Terms last changed. */
export const LEGAL_UPDATED = "November 29, 2026";
