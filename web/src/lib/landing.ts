/* Where the app opens after signing in when no page was asked for. A recruiter whose only search
   is still being set up (a draft) or has just gone live goes straight to it; everyone else
   starts on Today. This matches `lands` on the demo accounts in api/app/demo.py. */

import type { SearchSummary } from "@/lib/api/endpoints";

export function landingFor(searches: readonly SearchSummary[]): string {
  const only = searches.length === 1 ? searches[0] : undefined;
  if (only && (only.status === "draft" || only.status === "live")) return `/searches/${encodeURIComponent(only.id)}`;
  return "/";
}
