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

/* Whether anyone can create an account (VITE_OPEN_SIGNUP=true), or sign-up is invite-only and
   the site asks people to request an invite. Read on each call so tests can switch it. */
export function openSignup(): boolean {
  return import.meta.env.VITE_OPEN_SIGNUP === "true";
}

/* The site's main button: start a trial, or request an invite while sign-up is closed. */
export function startCta(): { to: string; label: string } {
  return openSignup()
    ? { to: "/signup", label: `Start your ${PLAN.trialDays}-day trial` }
    : { to: "/invite", label: "Request an invite" };
}

/* When the Privacy Policy and Terms last changed. */
export const LEGAL_UPDATED = "November 29, 2026";
