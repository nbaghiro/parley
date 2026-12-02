/* The connection card: Gmail or a provider key that stopped working, why, and the fix. For Gmail
   the fix leaves for Google's consent screen, which comes back to this page. A provider key is
   replaced in Settings. */

import { useState } from "react";

import type { Schema } from "@/lib/api/client";
import { startGmail } from "@/lib/api/gmail";
import { describeError } from "@/lib/api/http";
import { navigate } from "@/lib/router";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";

import type { CardProps } from "./types";
import { UnknownCard } from "./UnknownCard";

type ConnectionData = Schema<"ConnectionCard">;

function asConnection(data: unknown): ConnectionData | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  return typeof d.provider === "string" && typeof d.status === "string" ? (data as ConnectionData) : null;
}

export function ConnectionCard({ card, act }: CardProps) {
  const connection = asConnection(card.data);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!connection) return <UnknownCard card={card} />;
  const failed = connection.status === "failed";
  const gmail = connection.provider === "gmail";

  async function fix() {
    setBusy(true);
    setError(null);
    try {
      await act("reconnect");
      if (gmail) {
        // The page leaves for Google, so the button stays busy until it does.
        window.location.assign(await startGmail(window.location.pathname + window.location.search));
        return;
      }
      navigate("/settings");
    } catch (e) {
      setError(describeError(e, gmail ? "Gmail couldn't be reconnected. Try again from Settings." : "That didn't work. Try again from Settings."));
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
          <b className="font-semibold">{failed ? `${connection.name} stopped working` : `${connection.name} is connected`}</b>
          <div className="mt-0.5 text-[13.5px] text-mute">
            {failed
              ? `${connection.failure || "Parley couldn't use it."} ${gmail ? "Nothing sends until you reconnect." : "Sourcing with it is on hold until you replace the key."}`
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
            {gmail ? "Reconnect Gmail" : "Replace the key"}
          </Button>
        ) : null}
      </div>
    </Card>
  );
}
