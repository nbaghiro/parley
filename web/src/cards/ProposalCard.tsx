/* The proposal card: a change Parley suggests, such as a rubric change from the people the
   recruiter skipped, a search that has gone quiet, or a closing note. Accept applies it to the
   search; Dismiss leaves everything as it is. Nothing changes until the recruiter answers. The
   closing note lists each person it goes to and the note itself, which sends at once on Accept. */

import { useState } from "react";

import type { CardOf } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { Button } from "@/ui/Button";
import { Card, CardFooter, CardHeader } from "@/ui/Card";
import { Icon } from "@/ui/Icon";

import { changeLines, proposalOutcome } from "./proposal";
import type { CardProps } from "./types";

export function ProposalCard({ card: proposal, act }: CardProps<CardOf<"proposal">>) {
    const [busy, setBusy] = useState<"accept" | "dismiss" | null>(null);
    const [error, setError] = useState<string | null>(null);
    const open = proposal.status === "open";
    const lines = changeLines(proposal.change);

    async function run(verb: "accept" | "dismiss") {
        setBusy(verb);
        setError(null);
        try {
            await act(verb);
        } catch (e) {
            setError(
                describeError(
                    e,
                    verb === "accept"
                        ? "The suggestion couldn't be applied. Try again."
                        : "The suggestion couldn't be dismissed. Try again.",
                ),
            );
        } finally {
            setBusy(null);
        }
    }

    return (
        <Card need={open} label="Suggestion from Parley" data-card="proposal">
            <CardHeader
                need={open}
                icon={<Icon name="sparkle" size={14} />}
                title="Suggestion"
                sub={proposal.search_title ?? undefined}
            />
            <div className="px-4 pt-1 pb-3.5">
                <p className="m-0 font-prose text-[15.5px] leading-[1.55]">{proposal.why}</p>
                {lines.length ? (
                    <ul className="mt-2.5 mb-0 flex list-none flex-col gap-1 rounded-[10px] bg-soft px-3 py-2.5 text-[13px]">
                        {lines.map((line) => (
                            <li key={line}>{line}</li>
                        ))}
                    </ul>
                ) : null}
                {open && proposal.notes.length ? (
                    <ul
                        aria-label="Closing notes"
                        className="mt-2.5 mb-0 flex list-none flex-col gap-2 p-0"
                    >
                        {proposal.notes.map((note) => (
                            <li
                                key={note.name}
                                className="rounded-[10px] bg-soft px-3 py-2.5 text-[13px]"
                            >
                                <b className="font-semibold">To {note.name}</b>
                                <p className="mt-1 mb-0 whitespace-pre-line text-mute">
                                    {note.body}
                                </p>
                            </li>
                        ))}
                    </ul>
                ) : null}
                {error ? (
                    <p role="alert" className="mt-2 mb-0 text-[13px] text-bad">
                        {error}
                    </p>
                ) : null}
            </div>
            <CardFooter
                note={
                    open
                        ? lines.length
                            ? "Nothing changes until you accept."
                            : proposal.notes.length
                              ? "The notes send as soon as you accept."
                              : undefined
                        : proposalOutcome(proposal)
                }
            >
                {open ? (
                    <>
                        {proposal.can_dismiss ? (
                            <Button
                                variant="ghost"
                                size="sm"
                                busy={busy === "dismiss"}
                                disabled={busy !== null}
                                onClick={() => {
                                    run("dismiss").catch(() => undefined);
                                }}
                            >
                                Dismiss
                            </Button>
                        ) : null}
                        {proposal.can_accept ? (
                            <Button
                                variant="primary"
                                size="sm"
                                busy={busy === "accept"}
                                disabled={busy !== null}
                                onClick={() => {
                                    run("accept").catch(() => undefined);
                                }}
                            >
                                <Icon name="check" size={13} stroke={2.2} />
                                Accept
                            </Button>
                        ) : null}
                    </>
                ) : null}
            </CardFooter>
        </Card>
    );
}
