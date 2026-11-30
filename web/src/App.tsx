/* Routes and the session gate. Signed-out visitors see the marketing page at "/" and the auth
   pages; everyone else gets the Focus shell (d2-parley-focus.html) around the screen for the
   current path. */

import { lazy, Suspense, useEffect, type ReactNode } from "react";

import { GmailCallback } from "@/app/GmailCallback";
import { SessionProvider } from "@/app/SessionProvider";
import { Shell } from "@/app/Shell";
import { Offline, SignInUnavailable } from "@/screens/Offline";
import { CardsGallery } from "@/dev/CardsGallery";
import { Conversation } from "@/screens/Conversation";
import { GroundRules } from "@/screens/GroundRules";
import { NeedsYou } from "@/screens/NeedsYou";
import { NewSearch } from "@/screens/NewSearch";
import { Search } from "@/screens/Search";
import { NotYet } from "@/screens/NotYet";
import { Settings } from "@/screens/Settings";
import { Today } from "@/screens/Today";
import { SignIn } from "@/screens/auth/SignIn";
import { SignUp } from "@/screens/auth/SignUp";
import { Landing, SitePage } from "@/screens/marketing/Landing";
import { PUBLIC_ROUTES, SITE_ROUTES, matchRoute, navigate, redirectFor, useLocation, type Route } from "@/lib/router";
import { useSession } from "@/lib/session";
import { Link } from "@/ui/Link";
import { MarkTile } from "@/ui/Mark";

// Product videos for later use (/videos). Loaded on demand so the app never carries them.
const Videos = lazy(() => import("@/screens/videos/Videos").then((m) => ({ default: m.Videos })));

// The design explorer (/dev/explorer). Development only, open without signing in, loaded on demand.
const Explorer = import.meta.env.DEV
  ? lazy(() => import("@/dev/explorer/Explorer").then((m) => ({ default: m.Explorer })))
  : null;

export function App() {
  return (
    <SessionProvider>
      <Router />
    </SessionProvider>
  );
}

function Router() {
  const { pathname, href } = useLocation();
  const { status } = useSession();
  const route = matchRoute(pathname);
  const explorer = route.name === "devExplorer" && Explorer !== null;
  const redirect = explorer ? null : redirectFor(route, status, href);

  useEffect(() => {
    if (redirect) navigate(redirect, { replace: true });
  }, [redirect]);

  // The public pages don't depend on the session, so they never wait on it.
  if (SITE_ROUTES.has(route.name)) return <SitePage name={route.name} />;
  if (explorer && Explorer)
    return (
      <Suspense fallback={null}>
        <Explorer />
      </Suspense>
    );
  if (route.name === "videos")
    return (
      <Suspense fallback={null}>
        <Videos />
      </Suspense>
    );
  if (status === "loading" || redirect) return <Splash />;
  if (status === "anon" && route.name === "today") return <Landing />;
  if (status === "offline" && !PUBLIC_ROUTES.has(route.name)) return <Offline />;
  if (status === "unavailable" && !PUBLIC_ROUTES.has(route.name)) return <SignInUnavailable />;

  switch (route.name) {
    case "signin":
      return <SignIn />;
    case "signup":
      return <SignUp />;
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
      return <Conversation key={route.id} id={route.id} />;
    case "new":
      return <NewSearch />;
    case "search":
      return <Search key={route.id} id={route.id} />;
    case "devCards":
      // The card gallery is a development tool (plan 3.3); production builds leave it out.
      return import.meta.env.DEV ? <CardsGallery /> : notFound();
    default:
      return notFound();
  }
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

function Splash() {
  return (
    <div className="grid h-full place-items-center bg-bg" aria-busy="true" aria-label="Loading">
      <span className="opacity-40">
        <MarkTile size={32} markSize={20} />
      </span>
    </div>
  );
}
