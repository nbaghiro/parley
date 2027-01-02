/* The resume card: the people a lifted exclusion had stopped. Resume picks each of them up where
   they stopped, under their search's rules; Dismiss leaves them as they are. */

import { useState } from "react";

import type { CardOf } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { Button } from "@/ui/Button";
import { Card, CardFooter, CardHeader } from "@/ui/Card";
import { Icon } from "@/ui/Icon";

import type { CardProps } from "./types";

type Resume = CardOf<"resume">;

const STAGES: Partial<Record<Resume["people"][number]["stage"], string>> = {
    new: "waiting for review",
    approved: "approved, nothing sent yet",
    contacted: "contacted",
    replied: "replied, waiting for your answer",
    interested: "interested, waiting for your answer",
};

/** What the footer says once the card is answered, or when nobody on it can be picked up. */
function resumeOutcome(r: Pick<Resume, "status" | "resumed" | "people">): string | undefined {
    if (r.status === "withdrawn") return "Nobody here can be picked up any more.";
    if (r.status === "resolved") return r.resumed ? "Picked up again." : "Left as they are.";
    if (r.people.length === 0) return "Nobody here can be picked up any more.";
    return "Nothing changes until you choose.";
}

export function ResumeCard({ card, act }: CardProps<Resume>) {
    const [busy, setBusy] = useState<"resume" | "dismiss" | null>(null);
    const [error, setError] = useState<string | null>(null);
    const open = card.status === "open";

    async function run(verb: "resume" | "dismiss") {
        setBusy(verb);
        setError(null);
        try {
            await act(verb);
        } catch (e) {
            setError(
                describeError(
                    e,
                    verb === "resume"
                        ? "These people couldn't be picked up. Try again."
                        : "This couldn't be dismissed. Try again.",
                ),
            );
        } finally {
            setBusy(null);
        }
    }

    return (
        <Card need={open} label="People an exclusion had stopped" data-card="resume">
            <CardHeader
                need={open}
                icon={<Icon name="sparkle" size={14} />}
                title="Pick these people up again?"
            />
            <div className="px-4 pt-1 pb-3.5">
                <p className="m-0 font-prose text-[15.5px] leading-[1.55]">
                    You removed an exclusion that had stopped{" "}
                    {card.people.length === 1 ? "this person" : "these people"}. Resume picks each
                    of them up where they stopped, under their search's rules.
                </p>
                {card.people.length ? (
                    <ul className="mt-2.5 mb-0 flex list-none flex-col gap-1 rounded-[10px] bg-soft px-3 py-2.5 text-[13px]">
                        {card.people.map((p) => (
                            <li key={p.candidate_id}>
                                {p.name}
                                {p.company ? `, ${p.company}` : ""}
                                <span className="text-mute">
                                    {" "}
                                    · {p.search_title}, {STAGES[p.stage] ?? p.stage}
                                </span>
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
            <CardFooter note={resumeOutcome(card)}>
                {open ? (
                    <>
                        {card.can_dismiss ? (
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
                        {card.can_resume ? (
                            <Button
                                variant="primary"
                                size="sm"
                                busy={busy === "resume"}
                                disabled={busy !== null}
                                onClick={() => {
                                    run("resume").catch(() => undefined);
                                }}
                            >
                                <Icon name="check" size={13} stroke={2.2} />
                                Resume
                            </Button>
                        ) : null}
                    </>
                ) : null}
            </CardFooter>
        </Card>
    );
}
