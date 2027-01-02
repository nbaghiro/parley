/* Ground rules, "Never contact": one list across email and LinkedIn. Unsubscribes, bounces and
   spam complaints land here on their own and stay; the recruiter can add an address or a
   LinkedIn profile by hand and lift the ones they added. Every send is checked against it. */

import { useCallback, useEffect, useId, useRef, useState } from "react";

import {
    REASON_LABELS,
    addNeverContact,
    canRemove,
    entryProblem,
    listNeverContact,
    removeNeverContact,
    type Entry,
} from "@/lib/api/neverContact";
import { describeError } from "@/lib/api/http";
import { shortDate } from "@/lib/outreach";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { EmptyRow } from "@/ui/EmptyState";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

type ListState = { status: "loading" } | { status: "ready" } | { status: "failed"; error: unknown };

export function NeverContactList() {
    const inputId = useId();
    const noteId = useId();
    const [blocks, setBlocks] = useState<Entry[]>([]);
    const [list, setList] = useState<ListState>({ status: "loading" });
    const [value, setValue] = useState("");
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [done, setDone] = useState<string | null>(null);
    const input = useRef<HTMLInputElement>(null);

    const load = useCallback(() => {
        let live = true;
        listNeverContact().then(
            (rows) => {
                if (!live) return;
                setBlocks(rows);
                setList({ status: "ready" });
            },
            (e: unknown) => {
                if (live) setList({ status: "failed", error: e });
            },
        );
        return () => {
            live = false;
        };
    }, []);

    useEffect(() => load(), [load]);

    async function add() {
        setDone(null);
        const problem = entryProblem(value, blocks);
        if (problem) {
            setError(problem);
            return;
        }
        setBusy("add");
        setError(null);
        try {
            const added = await addNeverContact(value);
            setBlocks((all) => [added, ...all.filter((b) => b.id !== added.id)]);
            setValue("");
            setDone(
                `${added.value} is on the list. Parley won't contact them, and anything waiting for them has stopped.`,
            );
        } catch (e) {
            setError(describeError(e, "That couldn't be added. Try again."));
        } finally {
            setBusy(null);
        }
    }

    async function remove(block: Entry) {
        setBusy(block.id);
        setError(null);
        setDone(null);
        try {
            await removeNeverContact(block.id);
            setBlocks((all) => all.filter((b) => b.id !== block.id));
            setDone(`${block.value} is off the list.`);
            // The row that held the focused Remove is gone; the input is where to go on from.
            input.current?.focus();
        } catch (e) {
            setError(describeError(e, `${block.value} couldn't be removed. Try again.`));
        } finally {
            setBusy(null);
        }
    }

    return (
        <Card
            className="mt-0"
            label="Never contact"
            aria-busy={list.status === "loading" || undefined}
        >
            {list.status === "failed" ? (
                <div className="flex items-center gap-3 px-4 py-3">
                    <p role="alert" className="m-0 flex-1 text-[13px] text-mute">
                        {describeError(list.error, "The list couldn't be loaded.")}
                    </p>
                    <Button
                        size="sm"
                        onClick={() => {
                            setList({ status: "loading" });
                            load();
                        }}
                    >
                        Try again
                    </Button>
                </div>
            ) : list.status === "loading" ? (
                <div className="px-4 py-3.5" aria-label="Loading the list">
                    <div className="h-2.5 w-[48%] animate-pulse rounded-[5px] bg-soft2" />
                    <div className="mt-3 h-2.5 w-[36%] animate-pulse rounded-[5px] bg-soft2" />
                </div>
            ) : blocks.length === 0 ? (
                <EmptyRow icon="ban">
                    No one yet. When someone unsubscribes or an email bounces, the address is added
                    here.
                </EmptyRow>
            ) : (
                <ul aria-label="Never contact" className="m-0 list-none p-0">
                    {blocks.map((b) => (
                        <li
                            key={b.id}
                            className="flex items-center gap-3 border-t border-line px-4 py-2.5 first:border-t-0"
                        >
                            <span className="text-faint">
                                <Icon
                                    name={b.value.includes("@") ? "mail" : "linkedin"}
                                    size={14}
                                />
                            </span>
                            <div className="min-w-0 flex-1">
                                <div className="truncate text-[13.5px] font-medium">{b.value}</div>
                                <div className="text-[12px] text-faint">
                                    {b.name && b.name !== b.value ? `${b.name}, ` : ""}
                                    {REASON_LABELS[b.reason]}
                                    {shortDate(b.since) ? `, ${shortDate(b.since)}` : ""}
                                </div>
                            </div>
                            {canRemove(b) ? (
                                <Button
                                    variant="ghost"
                                    size="sm"
                                    busy={busy === b.id}
                                    disabled={busy !== null}
                                    aria-label={`Remove ${b.value}`}
                                    onClick={() => {
                                        remove(b).catch(() => undefined);
                                    }}
                                >
                                    Remove
                                </Button>
                            ) : (
                                <span
                                    className="text-[12px] text-faint"
                                    title="People who unsubscribed or bounced stay on the list."
                                >
                                    Stays on the list
                                </span>
                            )}
                        </li>
                    ))}
                </ul>
            )}
            <form
                className="flex flex-wrap items-start gap-2 border-t border-line px-4 py-2.5"
                onSubmit={(e) => {
                    e.preventDefault();
                    add().catch(() => undefined);
                }}
            >
                <div className="min-w-[220px] flex-1">
                    <label htmlFor={inputId} className="sr-only">
                        Email address or LinkedIn profile URL
                    </label>
                    <input
                        ref={input}
                        id={inputId}
                        value={value}
                        placeholder="name@company.com or linkedin.com/in/..."
                        autoComplete="off"
                        spellCheck={false}
                        aria-invalid={error ? true : undefined}
                        aria-describedby={noteId}
                        onChange={(e) => {
                            setValue(e.target.value);
                            setError(null);
                        }}
                        className="w-full border-0 bg-transparent py-1 text-[14px] text-ink outline-none placeholder:text-faint"
                    />
                    <p
                        id={noteId}
                        role={error ? "alert" : done ? "status" : undefined}
                        className={cx(
                            "m-0 text-[12.5px]",
                            error ? "text-bad" : done ? "text-good" : "sr-only",
                        )}
                    >
                        {error ??
                            done ??
                            "Parley never emails or drafts a LinkedIn note to anyone on this list."}
                    </p>
                </div>
                <Button
                    type="submit"
                    size="sm"
                    aria-label="Add to the list"
                    busy={busy === "add"}
                    disabled={value.trim() === "" || busy !== null}
                >
                    <Icon name="plus" size={14} /> Add
                </Button>
            </form>
        </Card>
    );
}
