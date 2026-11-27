/* M0: an empty page in the Focus layout. M1 replaces it with Today and the full sidebar. */

import { useEffect, useState } from "react";

import { checkHealth, type ApiStatus } from "@/lib/api/client";
import { formatDayLine } from "@/lib/format";

export function Home() {
  const [status, setStatus] = useState<ApiStatus>({ state: "checking" });

  useEffect(() => {
    let live = true;
    void checkHealth().then((next) => {
      if (live) setStatus(next);
    });
    return () => {
      live = false;
    };
  }, []);

  return (
    <div className="mx-auto max-w-column px-6 pt-[18vh] pb-24 text-center">
      <div className="text-[13px] text-faint">{formatDayLine(new Date())}</div>
      <h1 className="mx-0 mt-2.5 mb-4 font-prose text-[44px] leading-[1.1] font-normal tracking-[-0.02em]">
        Parley
      </h1>
      <p className="mx-auto mb-7 max-w-[46ch] font-prose text-[17px] leading-[1.6] text-mute">
        Sourcing and outreach for one recruiter, run from a single conversation.
      </p>
      <ApiStatusLine status={status} />
    </div>
  );
}

const DOWN_COPY: Record<Extract<ApiStatus, { state: "down" }>["reason"], string> = {
  not_running: "The API isn't running. Start it with make api, then reload.",
  database: "The API can't reach Postgres. Start it with make up, then reload.",
  error: "The API answered with an error. Check its log, then reload.",
};

export function ApiStatusLine({ status }: { status: ApiStatus }) {
  if (status.state === "checking") {
    return <p className="text-[13px] text-faint">Checking the API</p>;
  }
  if (status.state === "up") {
    return (
      <p className="inline-flex items-center gap-2 text-[13px] text-mute">
        <span className="size-1.5 rounded-full bg-good" aria-hidden="true" />
        API connected
      </p>
    );
  }
  return (
    <p className="inline-flex items-center gap-2 text-[13px] text-mute">
      <span className="size-1.5 rounded-full bg-bad" aria-hidden="true" />
      {DOWN_COPY[status.reason]}
    </p>
  );
}
