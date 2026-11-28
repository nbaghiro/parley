/* Routes and the session gate. Signed-out visitors see the marketing page at "/" and the auth
   pages; everyone else gets the Focus shell (d2-parley-focus.html) around the screen for the
   current path. */

import { useEffect, type ReactNode } from "react";

import { SessionProvider } from "@/app/SessionProvider";
import { Shell } from "@/app/Shell";
import { Offline, SignInUnavailable } from "@/screens/Offline";
import { SearchPlaceholder } from "@/screens/SearchPlaceholder";
import { NotYet } from "@/screens/NotYet";
import { Settings } from "@/screens/Settings";
import { Today } from "@/screens/Today";
import { SignIn } from "@/screens/auth/SignIn";
import { SignUp } from "@/screens/auth/SignUp";
import { Landing } from "@/screens/marketing/Landing";
import { PUBLIC_ROUTES, matchRoute, navigate, redirectFor, useLocation, type Route } from "@/lib/router";
import { useSession } from "@/lib/session";
import { Link } from "@/ui/Link";
import { MarkTile } from "@/ui/Mark";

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
  const redirect = redirectFor(route, status, href);

  useEffect(() => {
    if (redirect) navigate(redirect, { replace: true });
  }, [redirect]);

  if (status === "loading" || redirect) return <Splash />;
  if (status === "anon" && route.name === "today") return <Landing />;
  if (status === "offline" && !PUBLIC_ROUTES.has(route.name)) return <Offline />;
  if (status === "unavailable" && !PUBLIC_ROUTES.has(route.name)) return <SignInUnavailable />;

  switch (route.name) {
    case "signin":
      return <SignIn />;
    case "signup":
      return <SignUp />;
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
      return (
        <NotYet title="Ground rules">
          <p>
            This page will gather your approval mode, limits, hand-off rules, the never-contact list and recent
            decisions in one place. For now your rules live in Settings.
          </p>
          <p>
            <Link to="/settings" className="font-medium text-ink underline underline-offset-[3px]">
              Open Settings
            </Link>
          </p>
        </NotYet>
      );
    case "needs":
      return (
        <NotYet title="Needs you">
          <p>Approvals, drafts and replies from every search will collect here for review, one card at a time.</p>
          <p>Nothing can need you until a search is running, and searches aren't available yet.</p>
        </NotYet>
      );
    case "new":
      return (
        <NotYet title="New search">
          <p>
            Starting a search from a job description isn't available yet. When it is, you'll paste or attach the
            description here and Parley will reply with a plan you can edit.
          </p>
        </NotYet>
      );
    case "search":
      return <SearchPlaceholder id={route.id} />;
    case "devCards":
      return (
        <NotYet title="Cards">
          <p>The card gallery arrives with the card registry.</p>
        </NotYet>
      );
    default:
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
