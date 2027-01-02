/* Shown when /api/me gets no answer or a 5xx: the API or its database is down. SignInUnavailable
   is for the API answering but unable to check sign-in (Neon Auth's key set can't be fetched),
   where the session is probably fine and the recruiter only needs to try again. */

import { useEffect, useState } from "react";

import { checkHealth, offlineLine, type ApiStatus } from "@/lib/api/client";
import { useSession } from "@/lib/session";
import { Button } from "@/ui/Button";
import { MarkTile } from "@/ui/Mark";

export function Offline() {
    const [status, setStatus] = useState<ApiStatus>({ state: "checking" });

    useEffect(() => {
        let live = true;
        checkHealth()
            .then((next) => {
                if (live) setStatus(next);
            })
            .catch(() => undefined);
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
                <h1 className="m-0 mb-2 font-prose text-[30px] leading-[1.15] font-medium">
                    Parley can't reach its server
                </h1>
                <p className="m-0 mb-6 text-[14.5px] text-mute">{offlineLine(status)}</p>
                <Button
                    onClick={() => {
                        window.location.reload();
                    }}
                >
                    Reload
                </Button>
            </div>
        </div>
    );
}

export function SignInUnavailable() {
    const { refresh } = useSession();
    const [busy, setBusy] = useState(false);

    async function retry() {
        setBusy(true);
        try {
            await refresh();
        } finally {
            setBusy(false);
        }
    }

    return (
        <div className="grid min-h-full place-items-center bg-bg px-4">
            <div className="max-w-[420px] text-center">
                <div className="mb-6 flex justify-center">
                    <MarkTile />
                </div>
                <h1 className="m-0 mb-2 font-prose text-[30px] leading-[1.15] font-medium">
                    Sign-in is unavailable right now
                </h1>
                <p className="m-0 mb-6 text-[14.5px] text-mute" role="status">
                    Parley can't check your sign-in at the moment. Try again in a minute.
                </p>
                <Button
                    onClick={() => {
                        retry().catch(() => undefined);
                    }}
                    busy={busy}
                >
                    Try again
                </Button>
            </div>
        </div>
    );
}
