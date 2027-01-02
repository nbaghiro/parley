/* The people card (product.md, Cards; d2's candidate card): scored people with a one-line reason
   each, select some or all, then approve or skip them together. A name opens the candidate sheet.
   After a decision, the status line offers Undo, which moves the same people back to waiting.

   Keyboard, once a row has focus: J or the down arrow and K or the up arrow move between rows,
   X or Space selects the row, Enter or O opens the person, and A approves or S skips the
   selected people (the focused person when nobody is selected).

   On a closed search the card is for reading: people can still be opened, but there's nothing to
   select, approve or skip, and it isn't amber. */

import { useContext, useRef, useState, type KeyboardEvent } from "react";

import type { CardOf } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { openCandidate } from "@/lib/candidate";
import { Avatar } from "@/ui/Avatar";
import { Button } from "@/ui/Button";
import { Card, CardFooter, CardHeader } from "@/ui/Card";
import { Checkbox } from "@/ui/Checkbox";
import { FitScore } from "@/ui/FitScore";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

import {
    actedNote,
    canDecide,
    fitLabel,
    PEOPLE_CLOSED,
    peopleEmpty,
    peopleTitle,
    roleLine,
    selectionNote,
    shownLabel,
} from "./people";
import { CardEventsContext, type CardProps } from "./types";

const FAILED = {
    approve: "Those people couldn't be approved. Try again.",
    skip: "Those people couldn't be skipped. Try again.",
    undo: "Those people couldn't be moved back. Try again.",
} as const;

type PersonRow = CardOf<"people">["rows"][number];

export function PeopleCard({ card: people, act }: CardProps<CardOf<"people">>) {
    const events = useContext(CardEventsContext);
    const open = events.onOpenCandidate ?? openCandidate;
    const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
    const [busy, setBusy] = useState<"approve" | "skip" | "undo" | null>(null);
    const [note, setNote] = useState<{ tone: "good" | "bad"; text: string } | null>(null);
    // The last approve or skip, so its status line can offer Undo for the same people.
    const [last, setLast] = useState<string[] | null>(null);
    const list = useRef<HTMLUListElement>(null);

    // Selection only counts people still on the card: an approved row leaves when the card refreshes.
    const byId = new Map(people.rows.map((r) => [r.candidate_id, r]));
    const selected = [...picked].filter((id) => byId.has(id));
    const decidable = (id: string, verb: "approve" | "skip") => {
        const row = byId.get(id);
        // The server says who can't be approved: never contact, or the account's exclusions.
        return (
            row !== undefined &&
            canDecide(row.stage, verb) &&
            (verb !== "approve" || row.can_approve)
        );
    };
    const approvable = selected.filter((id) => decidable(id, "approve"));
    const skippable = selected.filter((id) => decidable(id, "skip"));
    const allPicked = people.rows.length > 0 && selected.length === people.rows.length;
    const locked = people.search_status === "closed";
    const need = people.filter === "proposed" && people.rows.length > 0 && !locked;
    const title = peopleTitle(people.filter, people.total);

    function toggle(id: string, on: boolean) {
        setNote(null);
        setLast(null);
        setPicked((current) => {
            const next = new Set(current);
            if (on) next.add(id);
            else next.delete(id);
            return next;
        });
    }

    function toggleAll() {
        setNote(null);
        setLast(null);
        setPicked(allPicked ? new Set() : new Set(people.rows.map((r) => r.candidate_id)));
    }

    async function run(verb: "approve" | "skip" | "undo", targets: string[], refocus?: number) {
        if (targets.length === 0) return;
        setBusy(verb);
        setNote(null);
        try {
            await act(verb, { candidate_ids: targets });
            setPicked(new Set());
            setLast(verb === "undo" ? null : targets);
            setNote({ tone: "good", text: actedNote(verb, targets.length) });
            if (refocus !== undefined) {
                // The people decided on leave the card, so focus stays at the same place in the list.
                requestAnimationFrame(() => {
                    const rows = list.current
                        ? [...list.current.querySelectorAll<HTMLElement>("[data-row]")]
                        : [];
                    rows[Math.min(refocus, rows.length - 1)]?.focus();
                });
            }
        } catch (e) {
            setLast(null);
            setNote({ tone: "bad", text: describeError(e, FAILED[verb]) });
        } finally {
            setBusy(null);
        }
    }

    function onKeyDown(event: KeyboardEvent<HTMLUListElement>) {
        if (event.metaKey || event.ctrlKey || event.altKey) return;
        const row =
            event.target instanceof Element
                ? event.target.closest<HTMLElement>("[data-row]")
                : null;
        const id = row?.dataset.row;
        if (!row || id === undefined || !list.current) return;
        const onRow = event.target === row;
        const rows = [...list.current.querySelectorAll<HTMLElement>("[data-row]")];
        const index = rows.indexOf(row);
        const key = event.key.toLowerCase();
        if (key === "j" || event.key === "ArrowDown") {
            event.preventDefault();
            rows[Math.min(rows.length - 1, index + 1)]?.focus();
        } else if (key === "k" || event.key === "ArrowUp") {
            event.preventDefault();
            rows[Math.max(0, index - 1)]?.focus();
        } else if ((key === "x" || (event.key === " " && onRow)) && !event.shiftKey && !locked) {
            event.preventDefault();
            toggle(id, !picked.has(id));
        } else if ((event.key === "Enter" && onRow) || key === "o") {
            event.preventDefault();
            open(id);
        } else if ((key === "a" || key === "s") && !event.shiftKey && busy === null && !locked) {
            const verb = key === "a" ? "approve" : "skip";
            const pool = selected.length > 0 ? selected : [id];
            const targets = pool.filter((t) => decidable(t, verb));
            if (targets.length === 0) return;
            event.preventDefault();
            event.stopPropagation();
            run(verb, targets, index).catch(() => undefined);
        }
    }

    return (
        <Card need={need} label={title} data-card="people">
            <CardHeader
                need={need}
                icon={<Icon name="users" size={15} />}
                title={title}
                sub={
                    shownLabel(people.rows.length, people.total) || people.search_title || undefined
                }
                right={
                    people.rows.length > 1 && !locked ? (
                        <Button
                            variant="ghost"
                            size="sm"
                            onClick={toggleAll}
                            disabled={busy !== null}
                        >
                            {allPicked ? "Clear selection" : "Select all"}
                        </Button>
                    ) : null
                }
            />
            {people.rows.length === 0 ? (
                <p className="m-0 border-t border-line px-4 py-3.5 text-[13.5px] text-mute">
                    {peopleEmpty(people.filter)}
                </p>
            ) : (
                <ul
                    ref={list}
                    aria-label={`${title}, list`}
                    className="m-0 list-none p-0"
                    onKeyDown={onKeyDown}
                >
                    {people.rows.map((row) => (
                        <Row
                            key={row.candidate_id}
                            row={row}
                            picked={picked.has(row.candidate_id)}
                            selectable={!locked}
                            onPick={(on) => {
                                toggle(row.candidate_id, on);
                            }}
                            onOpen={() => {
                                open(row.candidate_id);
                            }}
                        />
                    ))}
                </ul>
            )}
            {note ? (
                <div className="flex items-center justify-between gap-3 border-t border-line px-4 py-1.5">
                    <p
                        role={note.tone === "bad" ? "alert" : "status"}
                        className={cx(
                            "m-0 py-1 text-[13px]",
                            note.tone === "bad" ? "text-bad" : "text-good",
                        )}
                    >
                        {note.text}
                    </p>
                    {note.tone === "good" && last ? (
                        <Button
                            variant="ghost"
                            size="sm"
                            busy={busy === "undo"}
                            disabled={busy !== null}
                            onClick={() => {
                                run("undo", last).catch(() => undefined);
                            }}
                        >
                            Undo
                        </Button>
                    ) : null}
                </div>
            ) : null}
            {people.rows.length > 0 && locked ? (
                <p className="m-0 border-t border-line px-4 py-2.5 text-[13px] text-mute">
                    {PEOPLE_CLOSED}
                </p>
            ) : people.rows.length > 0 ? (
                <CardFooter
                    note={selectionNote(
                        selected.length,
                        people.rows.length,
                        people.total,
                        approvable.length,
                    )}
                >
                    <Button
                        variant="ghost"
                        size="sm"
                        busy={busy === "skip"}
                        disabled={busy !== null || skippable.length === 0}
                        onClick={() => {
                            run("skip", skippable).catch(() => undefined);
                        }}
                    >
                        Skip selected
                    </Button>
                    <Button
                        variant="primary"
                        size="sm"
                        busy={busy === "approve"}
                        disabled={busy !== null || approvable.length === 0}
                        onClick={() => {
                            run("approve", approvable).catch(() => undefined);
                        }}
                    >
                        <Icon name="check" size={14} stroke={2.2} />
                        {busy === "approve" ? "Approving" : "Approve selected"}
                    </Button>
                </CardFooter>
            ) : null}
        </Card>
    );
}

function Row({
    row,
    picked,
    selectable,
    onPick,
    onOpen,
}: {
    row: PersonRow;
    picked: boolean;
    selectable: boolean;
    onPick: (on: boolean) => void;
    onOpen: () => void;
}) {
    return (
        <li
            data-row={row.candidate_id}
            tabIndex={0}
            aria-label={`${row.name}, ${fitLabel(row.fit)}`}
            className={cx(
                "grid grid-cols-[22px_30px_minmax(0,1fr)_108px] items-center gap-x-3 border-t border-line px-4 py-2.5 outline-none first:border-t-0",
                "focus-visible:bg-soft",
                picked && "bg-acc-soft",
            )}
        >
            {selectable ? (
                <Checkbox checked={picked} onChange={onPick} label={`Select ${row.name}`} />
            ) : (
                <span aria-hidden="true" />
            )}
            <Avatar name={row.name} seed={row.candidate_id} />
            <div className="min-w-0">
                <div className="flex min-w-0 items-center gap-1.5 text-[14px] font-semibold">
                    <button
                        type="button"
                        onClick={onOpen}
                        className="cursor-pointer truncate border-0 bg-transparent p-0 text-left font-semibold text-ink hover:underline hover:underline-offset-[3px]"
                    >
                        {row.name}
                    </button>
                    <ReachIcons row={row} />
                </div>
                <div className="truncate text-[12.5px] text-mute">{roleLine(row)}</div>
            </div>
            <FitScore score={row.fit} />
            {row.reason ? (
                <div className="col-start-3 col-end-5 -mt-0.5 text-[13px] text-mute max-sm:col-start-1">
                    {row.reason}
                </div>
            ) : null}
            {row.left_out ? (
                <div className="col-start-3 col-end-5 -mt-0.5 text-[13px] font-medium text-ink max-sm:col-start-1">
                    {row.left_out}
                </div>
            ) : null}
        </li>
    );
}

function ReachIcons({ row }: { row: PersonRow }) {
    const parts: string[] = [];
    if (row.reach.email)
        parts.push(row.reach.email_status === "verified" ? "verified email" : "email found");
    if (row.reach.linkedin) parts.push("LinkedIn");
    if (parts.length === 0) return null;
    return (
        <span
            className="inline-flex flex-none items-center gap-1 text-faint"
            title={`Reach: ${parts.join(", ")}`}
        >
            <span className="sr-only">Reach: {parts.join(", ")}</span>
            {row.reach.email ? (
                <span className={row.reach.email_status === "verified" ? "text-good" : undefined}>
                    <Icon name="mail" size={12} />
                </span>
            ) : null}
            {row.reach.linkedin ? <Icon name="linkedin" size={12} /> : null}
        </span>
    );
}
