/* Coming back from Google's consent screen to a page other than Settings or Ground rules (the
   Gmail notice's Reconnect, say): `?gmail=` says how it went. This shows that once at the top of
   the page and drops it from the URL. Settings and Ground rules show it in their own Gmail
   section instead. */

import { useEffect, useState } from "react";

import { GMAIL_PARAM, gmailOutcome, withoutGmailParam, type GmailOutcome } from "@/lib/api/gmail";
import { navigate, useLocation } from "@/lib/router";
import { IconButton } from "@/ui/Button";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

export function GmailReturn({ skip }: { skip: boolean }) {
    const location = useLocation();
    const [note, setNote] = useState<GmailOutcome | null>(null);
    const value = skip ? null : location.search.get(GMAIL_PARAM);
    // The outcome is taken into state while rendering, the first time the URL carries it.
    const [seen, setSeen] = useState<string | null>(null);
    if (value !== seen) {
        setSeen(value);
        if (value) setNote(gmailOutcome(location.search));
    }

    useEffect(() => {
        if (value) navigate(withoutGmailParam(location.href), { replace: true });
    }, [value, location.href]);

    if (!note) return null;
    return (
        <div
            className={cx(
                "flex items-center gap-2 border-b border-line px-4 py-2 text-[13px]",
                note.tone === "good" ? "bg-soft text-good" : "bg-hl text-hl-ink",
            )}
        >
            <p role={note.tone === "bad" ? "alert" : "status"} className="m-0 flex-1">
                {note.text}
            </p>
            <IconButton
                label="Dismiss"
                onClick={() => {
                    setNote(null);
                }}
            >
                <Icon name="x" size={14} />
            </IconButton>
        </div>
    );
}
