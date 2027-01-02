/* Settings, "Email" (M4): the recruiter's Gmail. Approved emails send from it and replies to them
   are read from it. Connecting goes through Google's consent screen and comes back here with
   `?gmail=` saying how it went (lib/api/gmail.ts). */

import { useCallback, useEffect, useRef, useState } from "react";

import type { Schema } from "@/lib/api/client";
import {
    connectGmail,
    disconnectGmail,
    gmailLine,
    gmailOutcome,
    listConnections,
    withoutGmailParam,
    type Connection,
    type GmailOutcome,
} from "@/lib/api/gmail";
import { describeError } from "@/lib/api/http";
import { leaveThen, navigate, useLocation } from "@/lib/router";
import { useMe } from "@/lib/session";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

/** `returnTo` is the page Google's consent screen comes back to: Settings, or Ground rules. */
export function GmailConnection({ returnTo = "/settings" }: { returnTo?: string } = {}) {
    const me = useMe();
    const location = useLocation();
    const [connection, setConnection] = useState<
        Connection | Schema<"ConnectionSummary"> | undefined
    >(() => me.connections.find((c) => c.provider === "gmail"));
    const [loading, setLoading] = useState(true);
    const [loadError, setLoadError] = useState<unknown>(null);
    const [busy, setBusy] = useState<"connect" | "disconnect" | null>(null);
    const [confirm, setConfirm] = useState(false);
    // Where focus goes once the confirm row closes, so a keyboard user isn't sent back to the top.
    const refocus = useRef<"disconnect" | "connect" | null>(null);
    const disconnectButton = useRef<HTMLButtonElement>(null);
    const connectButton = useRef<HTMLButtonElement>(null);
    useEffect(() => {
        if (refocus.current === "disconnect") disconnectButton.current?.focus();
        if (refocus.current === "connect") connectButton.current?.focus();
        refocus.current = null;
    });

    function keep() {
        refocus.current = "disconnect";
        setConfirm(false);
    }
    // What came back from Google, read once from the URL.
    const [note, setNote] = useState<GmailOutcome | null>(() => gmailOutcome(location.search));

    const backFromGoogle = location.search.has("gmail");
    // Back from Google, what the session said about Gmail predates the callback, so the card
    // waits for the list rather than show a status the note beside it contradicts.
    const [returned] = useState(backFromGoogle);
    useEffect(() => {
        if (backFromGoogle) navigate(withoutGmailParam(location.href), { replace: true });
    }, [backFromGoogle, location.href]);

    // Bumped by a disconnect, so a list that was already on its way (read before the disconnect
    // landed) doesn't put the old connection back.
    const changed = useRef(0);

    const load = useCallback(() => {
        let live = true;
        const at = changed.current;
        listConnections().then(
            (rows) => {
                if (!live) return;
                if (at !== changed.current) {
                    setLoading(false);
                    return;
                }
                setConnection(rows.find((c) => c.provider === "gmail"));
                setLoading(false);
            },
            (e: unknown) => {
                if (!live) return;
                // The status line keeps what the session said; this says it may be out of date.
                setLoadError(e ?? new Error("failed"));
                setLoading(false);
            },
        );
        return () => {
            live = false;
        };
    }, []);

    useEffect(() => load(), [load]);

    async function connect() {
        setBusy("connect");
        setNote(null);
        try {
            await connectGmail(returnTo);
            // The page is leaving for Google; keep the button busy until it does.
        } catch (e) {
            setBusy(null);
            setNote({
                tone: "bad",
                text: describeError(e, "Gmail couldn't be connected. Try again in a minute."),
            });
        }
    }

    async function disconnect() {
        setBusy("disconnect");
        setNote(null);
        try {
            await disconnectGmail();
            changed.current += 1;
            refocus.current = "connect";
            setConnection(undefined);
            setConfirm(false);
            setNote({
                tone: "good",
                text: "Gmail is disconnected. Approved emails wait until you connect it again.",
            });
        } catch (e) {
            setNote({
                tone: "bad",
                text: describeError(e, "Gmail couldn't be disconnected. Try again."),
            });
        } finally {
            setBusy(null);
        }
    }

    const settling = returned && loading;
    const line = settling
        ? { text: "Checking Gmail…", tone: "neutral" as const }
        : gmailLine(connection);
    const failed = connection?.status === "failed";
    const full = connection && "other_mailboxes" in connection && !settling ? connection : null;
    const others = full
        ? new Intl.ListFormat("en", { type: "conjunction" }).format(full.other_mailboxes)
        : "";

    return (
        <Card className="mt-0" label="Gmail" need={failed} aria-busy={loading || undefined}>
            <div className={cx("px-4 py-3.5", failed && "bg-hl")}>
                <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
                    <span className="mt-0.5 text-faint">
                        <Icon name="mail" size={16} />
                    </span>
                    <div className="min-w-0 flex-1">
                        <h3 className="m-0 text-[14px] font-semibold">Gmail</h3>
                        <p className="mt-0.5 mb-0 text-[12.5px] text-mute">
                            Approved emails send from your Gmail, and Parley reads the replies to
                            them. It asks Google for permission to send and to read mail.
                        </p>
                        <p
                            data-testid="gmail-status"
                            className={cx(
                                "mt-1.5 mb-0 text-[12.5px] font-medium",
                                line.tone === "good"
                                    ? "text-good"
                                    : line.tone === "bad"
                                      ? "text-bad"
                                      : "text-faint",
                            )}
                        >
                            {line.text}
                        </p>
                        {others && full ? (
                            <p
                                data-testid="gmail-other-mailboxes"
                                className="mt-1.5 mb-0 text-[12.5px] text-mute"
                            >
                                Replies to the emails sent from {others} arrive in that mailbox,
                                which Parley can't read while {full.handle} is connected. Connect{" "}
                                {others} again to read them.
                            </p>
                        ) : null}
                    </div>
                    <div className="flex items-center gap-1.5">
                        {settling ? null : !connection || failed ? (
                            <Button
                                ref={connectButton}
                                variant="primary"
                                size="sm"
                                busy={busy === "connect"}
                                disabled={busy !== null}
                                onClick={() => {
                                    leaveThen(() => {
                                        connect().catch(() => undefined);
                                    });
                                }}
                            >
                                {failed
                                    ? "Reconnect Gmail"
                                    : busy === "connect"
                                      ? "Opening Google"
                                      : "Connect Gmail"}
                            </Button>
                        ) : null}
                        {connection && !confirm && !settling ? (
                            <Button
                                ref={disconnectButton}
                                variant="ghost"
                                size="sm"
                                disabled={busy !== null}
                                onClick={() => {
                                    setConfirm(true);
                                }}
                            >
                                Disconnect
                            </Button>
                        ) : null}
                    </div>
                </div>
                {confirm ? (
                    <div
                        role="group"
                        aria-label="Disconnect Gmail"
                        className="mt-3 flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-soft px-3 py-2"
                        onKeyDown={(e) => {
                            if (e.key === "Escape" && busy === null) {
                                e.stopPropagation();
                                keep();
                            }
                        }}
                    >
                        <span className="mr-auto text-[13px]">
                            Disconnect Gmail? Nothing sends and replies aren't read until you
                            connect it again.
                        </span>
                        <Button
                            variant="ghost"
                            size="sm"
                            autoFocus
                            disabled={busy !== null}
                            onClick={keep}
                        >
                            Keep it
                        </Button>
                        <Button
                            size="sm"
                            busy={busy === "disconnect"}
                            onClick={() => {
                                disconnect().catch(() => undefined);
                            }}
                        >
                            Disconnect
                        </Button>
                    </div>
                ) : null}
                {loadError ? (
                    <div className="mt-2.5 flex items-center gap-3">
                        <p role="alert" className="m-0 flex-1 text-[12.5px] text-mute">
                            {describeError(loadError, "Gmail's status couldn't be loaded.")}
                        </p>
                        <Button
                            size="sm"
                            onClick={() => {
                                setLoadError(null);
                                setLoading(true);
                                load();
                            }}
                        >
                            Try again
                        </Button>
                    </div>
                ) : null}
                {note ? (
                    <p
                        role={note.tone === "bad" ? "alert" : "status"}
                        className={cx(
                            "m-0 mt-2.5 text-[12.5px]",
                            note.tone === "bad" ? "text-bad" : "text-good",
                        )}
                    >
                        {note.text}
                    </p>
                ) : null}
            </div>
        </Card>
    );
}
