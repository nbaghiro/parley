/* Routes and the session gate. Signed-out visitors see the marketing page at "/" and the auth
   pages; everyone else gets the Focus shell (d2-parley-focus.html) around the screen for the
   current path. */

import { lazy, Suspense, useEffect, type JSX, type ReactNode } from "react";

import { GmailCallback } from "@/app/GmailCallback";
import { SessionProvider } from "@/app/SessionProvider";
import { Shell } from "@/app/Shell";
import { Offline, SignInUnavailable } from "@/screens/Offline";
import { Activity } from "@/screens/Activity";
import { GroundRules } from "@/screens/GroundRules";
import { NeedsYou } from "@/screens/NeedsYou";
import { NewSearch } from "@/screens/NewSearch";
import { People } from "@/screens/People";
import { Search } from "@/screens/Search";
import { NotYet } from "@/screens/NotYet";
import { Settings } from "@/screens/Settings";
import { Today } from "@/screens/Today";
import { ResetPassword } from "@/screens/auth/ResetPassword";
import { SignIn } from "@/screens/auth/SignIn";
import { SignUp } from "@/screens/auth/SignUp";
import { Contact } from "@/screens/marketing/Contact";
import { Invite } from "@/screens/marketing/Invite";
import { Home } from "@/screens/marketing/Home";
import { HowItWorks } from "@/screens/marketing/HowItWorks";
import { Pricing } from "@/screens/marketing/Pricing";
import { Privacy } from "@/screens/marketing/Privacy";
import { Security } from "@/screens/marketing/Security";
import { Terms } from "@/screens/marketing/Terms";
import { personPath } from "@/lib/candidate";
import { PUBLIC_ROUTES, SITE_ROUTES, matchRoute, navigate, redirectFor, useLocation, type Route, type RouteName } from "@/lib/router";
import { useSession } from "@/lib/session";
import { Link } from "@/ui/Link";
import { Splash } from "@/ui/Splash";

// Product videos for later use (/videos). Loaded on demand so the app never carries them.
const Videos = lazy(() => import("@/screens/videos/Videos").then((m) => ({ default: m.Videos })));

export function App() {
  return (
    <SessionProvider>
      <Screen />
    </SessionProvider>
  );
}

function Screen() {
  const { pathname, href } = useLocation();
  const { status } = useSession();
  const route = matchRoute(pathname);
  const redirect = redirectFor(route, status, href);

  useEffect(() => {
    if (redirect) navigate(redirect, { replace: true });
  }, [redirect]);

  // The public pages don't depend on the session, so they never wait on it.
  if (SITE_ROUTES.has(route.name)) return <SitePage name={route.name} />;
  if (route.name === "videos")
    return (
      <Suspense fallback={null}>
        <Videos />
      </Suspense>
    );
  if (status === "loading" || redirect) return <Splash />;
  if (status === "anon" && route.name === "today") return <Home />;
  if (status === "offline" && !PUBLIC_ROUTES.has(route.name)) return <Offline />;
  if (status === "unavailable" && !PUBLIC_ROUTES.has(route.name)) return <SignInUnavailable />;

  switch (route.name) {
    case "signin":
      return <SignIn />;
    case "signup":
      return <SignUp />;
    case "reset":
      return <ResetPassword />;
    case "gmailCallback":
      return <GmailCallback />;
    default:
      return <Shell route={route}>{screenFor(route)}</Shell>;
  }
}

function screenFor(route: Route): ReactNode {
  switch (route.name) {
    case "today":
      return <Today />;
    case "settings":
      return <Settings />;
    case "rules":
      return <GroundRules />;
    case "needs":
      return <NeedsYou />;
    case "conversation":
      // An older link to one person's conversation: their sheet on People now holds it.
      return <Redirect to={personPath(route.id)} />;
    case "people":
      return <People />;
    case "activity":
      return <Activity />;
    case "new":
      return <NewSearch />;
    case "search":
      return <Search key={route.id} id={route.id} />;
    default:
      return notFound();
  }
}

/* The public site's pages, open to everyone. */
const SITE_PAGES: Partial<Record<RouteName, () => JSX.Element>> = {
  home: Home,
  pricing: Pricing,
  how: HowItWorks,
  security: Security,
  privacy: Privacy,
  terms: Terms,
  contact: Contact,
  invite: Invite,
};

function SitePage({ name }: { name: RouteName }) {
  const Page = SITE_PAGES[name] ?? Home;
  // Keyed so moving between pages starts each one at the top.
  return <Page key={name} />;
}

function Redirect({ to }: { to: string }) {
  useEffect(() => navigate(to, { replace: true }), [to]);
  return null;
}

function notFound(): ReactNode {
  return (
    <NotYet title="Page not found">
      <p>There's nothing at this address.</p>
      <p>
        <Link to="/" className="font-medium text-ink underline underline-offset-[3px]">
          Go to Today
        </Link>
      </p>
    </NotYet>
  );
}

