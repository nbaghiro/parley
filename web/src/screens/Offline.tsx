/* Shown when /api/me gets no answer: the API or its database is down. */

import { useEffect, useState } from "react";

import { checkHealth, offlineLine, type ApiStatus } from "@/lib/api/client";
import { Button } from "@/ui/Button";
import { MarkTile } from "@/ui/Mark";

export function Offline() {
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
    <div className="grid min-h-full place-items-center bg-bg px-4">
      <div className="max-w-[420px] text-center">
        <div className="mb-6 flex justify-center">
          <MarkTile />
        </div>
        <h1 className="m-0 mb-2 font-prose text-[30px] leading-[1.15] font-medium">Parley can't reach its server</h1>
        <p className="m-0 mb-6 text-[14.5px] text-mute">{offlineLine(status)}</p>
        <Button onClick={() => window.location.reload()}>Reload</Button>
      </div>
    </div>
  );
}
