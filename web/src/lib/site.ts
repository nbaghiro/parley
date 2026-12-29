/* Facts the public pages share: who runs Parley, how to reach us, the plan's price and the date
   the legal pages took effect. The domain isn't chosen yet, so the contact addresses come from
   the build's environment (VITE_SUPPORT_EMAIL, VITE_PRIVACY_EMAIL) and otherwise follow the
   host the site is served from. */

export const COMPANY = {
    legalName: "GalleoApp, Inc.",
    location: "Vancouver, British Columbia, Canada",
    governingLaw:
        "the Province of British Columbia and the federal laws of Canada that apply there",
};

function hostAddress(local: string): string {
    const host =
        typeof window === "undefined"
            ? "localhost"
            : window.location.hostname.replace(/^www\./, "");
    return `${local}@${host}`;
}

/** The build's address when it set a non-empty one, otherwise `<local>@<host>`. */
function address(configured: string | undefined, local: string): string {
    return configured !== undefined && configured !== "" ? configured : hostAddress(local);
}

export const SUPPORT_EMAIL = address(import.meta.env.VITE_SUPPORT_EMAIL, "support");
export const PRIVACY_EMAIL = address(import.meta.env.VITE_PRIVACY_EMAIL, "privacy");

export const PLAN = {
    name: "Parley",
    monthly: 99,
    annual: 990,
    currency: "USD",
    trialDays: 14,
};

/* When the Privacy Policy and Terms last changed. */
export const LEGAL_UPDATED = "November 29, 2026";
