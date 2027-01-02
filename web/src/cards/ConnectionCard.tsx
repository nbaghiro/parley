/* The connection card: a Gmail that stopped working, why, and the fix, which leaves for Google's
   consent screen and comes back to this page. Gmail is the only connection a recruiter makes;
   People Data Labs and the email checks run on Parley's own keys. */

import { useState } from "react";

import type { CardOf } from "@/lib/api/conversation";
import { startGmail } from "@/lib/api/gmail";
import { describeError } from "@/lib/api/http";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";

import type { CardProps } from "./types";

export function ConnectionCard({ card: connection, act }: CardProps<CardOf<"connection">>) {
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const failed = connection.status === "failed";

    async function fix() {
        setBusy(true);
        setError(null);
        try {
            await act("reconnect");
            // The page leaves for Google, so the button stays busy until it does.
            window.location.assign(
                await startGmail(window.location.pathname + window.location.search),
            );
            return;
        } catch (e) {
            setError(describeError(e, "Gmail couldn't be reconnected. Try again from Settings."));
        }
        setBusy(false);
    }

    return (
        <Card need={failed} label={`${connection.name} connection`} data-card="connection">
            <div className="flex items-start gap-3 px-4 py-3.5">
                <span className={failed ? "mt-0.5 text-bad" : "mt-0.5 text-good"}>
                    <Icon name={failed ? "unlink" : "check"} size={16} />
                </span>
                <div className="min-w-0 flex-1">
                    <b className="font-semibold">
                        {failed
                            ? `${connection.name} stopped working`
                            : `${connection.name} is connected`}
                    </b>
                    <div className="mt-0.5 text-[13.5px] text-mute">
                        {failed
                            ? `${connection.failure ?? "Parley couldn't use it."} Nothing sends until you reconnect.`
                            : connection.handle}
                    </div>
                    {error ? (
                        <p role="alert" className="mt-1.5 mb-0 text-[13px] text-bad">
                            {error}
                        </p>
                    ) : null}
                </div>
                {failed ? (
                    <Button
                        size="sm"
                        busy={busy}
                        onClick={() => {
                            fix().catch(() => undefined);
                        }}
                    >
                        Reconnect {connection.name}
                    </Button>
                ) : null}
            </div>
        </Card>
    );
}
