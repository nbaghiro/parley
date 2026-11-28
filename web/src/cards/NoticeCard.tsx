/* The notice card (plan 5): an error or a limit, what happened, and the fix as one button, with
   Dismiss beside it. It takes the amber edge while it still needs the recruiter. When the fix is
   `retry`, the screen around it sends the recruiter's message again (CardEvents). When it's
   `reconnect_gmail`, the API resolves the notice and the button then leaves for Google's consent
   screen, which comes back to this page. */

import { useState } from "react";

import { startGmail } from "@/lib/api/gmail";
import { describeError } from "@/lib/api/http";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

import { toNoticeData } from "./shapes";
import type { CardProps } from "./types";

export function NoticeCard({ card, act }: CardProps) {
  const notice = toNoticeData(card.data);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const need = !notice.resolved && notice.level !== "info";

  async function run(verb: string) {
    setBusy(verb);
    setError(null);
    if (verb === "reconnect_gmail") {
      try {
        // The consent URL first, so a server that can't connect Gmail leaves the notice open.
        // Then the API resolves the notice and the page leaves for Google, so the button stays
        // busy until it does.
        const url = await startGmail(window.location.pathname + window.location.search);
        await act(verb);
        window.location.assign(url);
      } catch (e) {
        setError(describeError(e, "Gmail couldn't be reconnected. Try again from Settings."));
        setBusy(null);
      }
      return;
    }
    try {
      await act(verb);
    } catch (e) {
      setError(describeError(e, "That didn't work. Try again."));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card need={need} label={notice.title || "Notice"} data-card="notice" className={cx(notice.resolved && "opacity-[.55]")}>
      <div className="flex items-start gap-3 px-4 py-3.5">
        <span className={cx("mt-0.5", notice.level === "error" ? "text-bad" : notice.level === "info" ? "text-acc" : "text-warn")}>
          <Icon name={notice.resolved ? "check" : "alert"} size={16} />
        </span>
        <div className="min-w-0 flex-1">
          {notice.title ? <b className="font-semibold">{notice.title}</b> : null}
          {notice.text ? <div className={cx("text-[13.5px] text-mute", notice.title && "mt-0.5")}>{notice.text}</div> : null}
          {error ? (
            <p role="alert" className="mt-1.5 mb-0 text-[13px] text-bad">
              {error}
            </p>
          ) : null}
        </div>
        {!notice.resolved ? (
          <div className="flex flex-none items-center gap-1.5">
            <Button variant="ghost" size="sm" busy={busy === "dismiss"} disabled={busy !== null} onClick={() => void run("dismiss")}>
              Dismiss
            </Button>
            {notice.fix ? (
              <Button size="sm" busy={busy === notice.fix.verb} disabled={busy !== null} onClick={() => void run(notice.fix!.verb)}>
                {notice.fix.label}
              </Button>
            ) : null}
          </div>
        ) : null}
        {notice.resolved ? <span className="text-[12.5px] text-good">Resolved</span> : null}
      </div>
    </Card>
  );
}
