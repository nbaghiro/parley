/* The public site: the home page at "/" for signed-out visitors, and the pages anyone can open. */

import type { JSX } from "react";

import type { RouteName } from "@/lib/router";
import { Contact } from "@/screens/marketing/Contact";
import { Home } from "@/screens/marketing/Home";
import { HowItWorks } from "@/screens/marketing/HowItWorks";
import { Pricing } from "@/screens/marketing/Pricing";
import { Privacy } from "@/screens/marketing/Privacy";
import { Security } from "@/screens/marketing/Security";
import { Terms } from "@/screens/marketing/Terms";

export function Landing() {
  return <Home />;
}

const PAGES: Partial<Record<RouteName, () => JSX.Element>> = {
  pricing: Pricing,
  how: HowItWorks,
  security: Security,
  privacy: Privacy,
  terms: Terms,
  contact: Contact,
};

export function SitePage({ name }: { name: RouteName }) {
  const Page = PAGES[name] ?? Home;
  // Keyed so moving between pages starts each one at the top.
  return <Page key={name} />;
}
