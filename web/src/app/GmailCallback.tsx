/* `/connect/gmail`: where Google's consent screen sends the browser back. The page hands `code`
   and `state` (or `error`) to the API with the recruiter's bearer token, then goes to the page
   the connection was started from, which says how it went (`?gmail=`). See lib/api/gmail.ts for
   why this goes through the web app rather than straight to the API. Signed out, the router
   sends the visitor to sign in first and back here after. */

import { useEffect } from "react";

import { finishGmail } from "@/lib/api/gmail";
import { navigate, useLocation } from "@/lib/router";
import { MarkTile } from "@/ui/Mark";

export function GmailCallback() {
  const { search } = useLocation();
  const query = search.toString();

  useEffect(() => {
    let live = true;
    void finishGmail(new URLSearchParams(query)).then((to) => {
      if (live) navigate(to, { replace: true });
    });
    return () => {
      live = false;
    };
  }, [query]);

  return (
    <div className="grid h-full place-items-center bg-bg" aria-busy="true">
      <div className="flex flex-col items-center gap-3">
        <span className="opacity-40">
          <MarkTile size={32} markSize={20} />
        </span>
        <p role="status" className="m-0 text-[13px] text-mute">
          Connecting Gmail
        </p>
      </div>
    </div>
  );
}
