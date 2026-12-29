/* Needs you (d2's review screen): every open decision across searches as its card, hand-offs
   first, then replies, messages, people, Parley's suggestions and connections that stopped
   working, with their fix. It's reviewed from the keyboard: J and K move between cards, A
   approves or sends the focused one, E edits a draft or an answer, and S skips. The people
   waiting for review can be approved together. Acted-on cards stay where they are, marked done,
   so the list doesn't move under the recruiter; the next card waiting takes focus. */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ThreadCard } from "@/cards/registry";
import { CardEventsContext, type CardEvents } from "@/cards/types";
import { resolveDecisions } from "@/lib/api/decisions";
import { describeError } from "@/lib/api/http";
import { cardStore } from "@/lib/cards";
import { isTypingTarget } from "@/lib/keys";
import {
    KIND_LABELS,
    batchable,
    getNeeds,
    inTab,
    mergeReview,
    parseTab,
    nextWaiting,
    progressLabel,
    step,
    visibleTabs,
    type NeedItem,
    type Tab,
} from "@/lib/needs";
import { useLocation } from "@/lib/router";
import { reloadSearches, useSearches } from "@/lib/searches";
import { timeLabel } from "@/thread/days";
import { Button } from "@/ui/Button";
import { EmptyRow, EmptyState } from "@/ui/EmptyState";
import { Icon } from "@/ui/Icon";
import { Kbd } from "@/ui/Kbd";
import { Link } from "@/ui/Link";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";

/** How often the list is read again while the page is open, for work the worker adds. */
const POLL_MS = 15_000;

type State =
    | { status: "loading" }
    | { status: "failed"; error: unknown }
    | { status: "ready"; items: NeedItem[]; cleared: Set<string>; updatedAt: Date };

/** The element J and K focus inside a review item: the card itself when it takes focus (draft,
    reply), the first person on a people card, or the item's frame. */
function focusTarget(item: HTMLElement): HTMLElement {
    return item.querySelector<HTMLElement>('[data-card][tabindex="0"], [data-row]') ?? item;
}

export function NeedsYou() {
    const [state, setState] = useState<State>({ status: "loading" });
    const location = useLocation();
    // The needs card's Open lands on its line's tab (`/needs?tab=people`).
    const urlTab = location.search.get("tab");
    const [tab, setTab] = useState<Tab>(() => parseTab(urlTab));
    const [tabFromUrl, setTabFromUrl] = useState(urlTab);
    if (urlTab !== tabFromUrl) {
        setTabFromUrl(urlTab);
        setTab(parseTab(urlTab));
    }
    const searches = useSearches();
    const list = useRef<HTMLDivElement>(null);
    // The card the recruiter just acted on from the keyboard, so focus can move on once it clears.
    const advanceFrom = useRef<string | null>(null);
    // Only the newest read is applied, so a slow poll can't put back cards an action replaced.
    const latest = useRef(0);
    const [batch, setBatch] = useState<{
        busy: boolean;
        note: { tone: "good" | "bad"; text: string } | null;
    }>({ busy: false, note: null });

    const load = useCallback(async (initial: boolean) => {
        const request = ++latest.current;
        try {
            const needs = await getNeeds();
            if (request !== latest.current) return;
            for (const item of needs.items) cardStore.put(item.card);
            setState((current) => {
                if (initial || current.status !== "ready") {
                    return {
                        status: "ready",
                        items: needs.items,
                        cleared: new Set(),
                        updatedAt: new Date(),
                    };
                }
                const merged = mergeReview(current.items, needs.items);
                // Something cleared stays cleared until it's waiting again.
                const cleared = new Set(
                    [...current.cleared, ...merged.cleared].filter(
                        (k) => !needs.items.some((i) => i.key === k),
                    ),
                );
                return { status: "ready", items: merged.items, cleared, updatedAt: new Date() };
            });
        } catch (error) {
            if (request !== latest.current) return;
            // A failed refresh keeps the list on screen; only a first load shows the failure.
            setState((current) =>
                current.status === "ready" && !initial ? current : { status: "failed", error },
            );
        }
    }, []);

    useEffect(() => {
        load(true).catch(() => undefined);
        const timer = setInterval(() => {
            if (document.visibilityState === "visible") load(false).catch(() => undefined);
        }, POLL_MS);
        return () => {
            clearInterval(timer);
        };
    }, [load]);

    const items = state.status === "ready" ? state.items : [];
    const cleared = state.status === "ready" ? state.cleared : new Set<string>();
    const shown = items.filter((i) => inTab(i, tab));
    const present = visibleTabs(items);
    // A tab asked for in the URL stays in the row even when nothing of its kind is waiting.
    const tabs = present.includes(tab) ? present : [...present, tab];
    const waiting = items.filter((i) => !cleared.has(i.key));

    const itemElements = useCallback(
        () => [...(list.current?.querySelectorAll<HTMLElement>("[data-review-item]") ?? [])],
        [],
    );

    const focusIndex = useCallback(
        (index: number) => {
            const el = itemElements()[index];
            if (!el) return;
            const target = focusTarget(el);
            target.focus();
            target.scrollIntoView({ block: "nearest" });
        },
        [itemElements],
    );

    const currentIndex = useCallback(() => {
        const active = document.activeElement;
        return itemElements().findIndex((el) => active instanceof Node && el.contains(active));
    }, [itemElements]);

    // When the card acted on from the keyboard has cleared, the next one waiting takes focus.
    useEffect(() => {
        const key = advanceFrom.current;
        if (!key || state.status !== "ready" || !state.cleared.has(key)) return;
        advanceFrom.current = null;
        const keys = itemElements().map((el) => el.dataset.reviewItem ?? "");
        const at = keys.indexOf(key);
        const next = nextWaiting(keys, state.cleared, at);
        if (next >= 0) focusIndex(next);
    }, [state, itemElements, focusIndex]);

    useEffect(() => {
        function onKey(event: KeyboardEvent) {
            if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return;
            if (isTypingTarget(event.target)) return;
            // The candidate sheet, or any dialog, has the keyboard while it's open.
            if (document.querySelector('[role="dialog"]')) return;
            const key = event.key.toLowerCase();
            const elements = itemElements();
            if (elements.length === 0) return;
            const index = currentIndex();
            if (key === "j" || key === "k") {
                event.preventDefault();
                // Before the card's own handler, so J and K move between cards, not people on a card.
                event.stopPropagation();
                focusIndex(step(index, elements.length, key === "j" ? 1 : -1));
                return;
            }
            if ((key === "a" || key === "e" || key === "s") && !event.shiftKey) {
                const el = elements[index >= 0 ? index : 0];
                if (!el) return;
                const target = focusTarget(el);
                advanceFrom.current = el.dataset.reviewItem ?? null;
                if (document.activeElement === target || target.contains(document.activeElement))
                    return;
                // Nothing in the card has focus yet: focus it and hand it the key.
                event.preventDefault();
                event.stopPropagation();
                target.focus();
                target.dispatchEvent(
                    new KeyboardEvent("keydown", {
                        key: event.key,
                        bubbles: true,
                        cancelable: true,
                    }),
                );
            }
        }
        window.addEventListener("keydown", onKey, { capture: true });
        return () => {
            window.removeEventListener("keydown", onKey, { capture: true });
        };
    }, [itemElements, currentIndex, focusIndex]);

    const events = useMemo<CardEvents>(
        () => ({
            onActed: () => {
                load(false).catch(() => undefined);
                reloadSearches().catch(() => undefined);
            },
        }),
        [load],
    );

    const approvable = batchable(
        state.status === "ready" ? state.items : [],
        state.status === "ready" ? state.cleared : new Set(),
    );

    async function approveAll() {
        const ids = approvable.flatMap((i) => (i.decisionId ? [i.decisionId] : []));
        if (ids.length === 0) return;
        setBatch({ busy: true, note: null });
        try {
            const done = await resolveDecisions(ids, "approve");
            cardStore.refresh(
                (key) =>
                    approvable.some((i) => i.key === key) ||
                    key.startsWith("needs:") ||
                    key.startsWith("people:"),
            );
            setBatch({
                busy: false,
                note: {
                    tone: "good",
                    text: `Approved ${done.resolved === 1 ? "1 person" : `${String(done.resolved)} people`}. Parley drafts their intros next.`,
                },
            });
            await load(false);
            reloadSearches().catch(() => undefined);
        } catch (error) {
            setBatch({
                busy: false,
                note: {
                    tone: "bad",
                    text: describeError(
                        error,
                        "Those people couldn't be approved. Nothing was changed. Try again.",
                    ),
                },
            });
        }
    }

    const titleOf = (item: NeedItem) =>
        item.searchTitle ||
        (item.searchId ? (searches.searches.find((s) => s.id === item.searchId)?.title ?? "") : "");

    return (
        <CardEventsContext.Provider value={events}>
            <TopBar parts={["Needs you"]} need={waiting.length} />
            <div className="flex-1 overflow-auto">
                <div className="mx-auto max-w-column px-6 pt-5 pb-24 max-md:px-4">
                    <h1 className="mx-0 mt-3 mb-2 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">
                        Needs you
                    </h1>
                    <p className="m-0 max-w-[60ch] text-[15px] leading-[1.55] text-mute">
                        Everything waiting on a decision, across all your searches. What you approve
                        applies right away, and Parley carries on from there.
                    </p>

                    {state.status === "loading" ? (
                        <div aria-busy="true" aria-label="Loading what needs you" className="pt-6">
                            <p className="m-0 mb-4 text-[13px] text-faint">
                                Loading what needs you.
                            </p>
                            {[0, 1].map((i) => (
                                <div
                                    key={i}
                                    className="mt-3.5 rounded-[14px] border border-line px-4 py-3.5"
                                >
                                    <div className="h-2.5 w-[42%] animate-pulse rounded-[5px] bg-soft2" />
                                    <div className="mt-3 h-2.5 w-[84%] animate-pulse rounded-[5px] bg-soft2" />
                                </div>
                            ))}
                        </div>
                    ) : state.status === "failed" ? (
                        <div className="flex flex-col items-start gap-3 pt-8">
                            <p role="alert" className="m-0 text-[14px] text-mute">
                                {describeError(state.error, "What needs you couldn't be loaded.")}
                            </p>
                            <Button
                                size="sm"
                                onClick={() => {
                                    setState({ status: "loading" });
                                    load(true).catch(() => undefined);
                                }}
                            >
                                Try again
                            </Button>
                        </div>
                    ) : items.length === 0 ? (
                        <EmptyState
                            icon="inbox"
                            title="All clear"
                            status="Nothing waiting"
                            className="mt-7"
                            lead="Nothing needs you right now."
                            action={
                                <Link
                                    to="/"
                                    className="text-[13px] font-medium text-mute no-underline hover:text-ink"
                                >
                                    Go to Today
                                </Link>
                            }
                        >
                            When Parley finds people, drafts a message, gets a reply or hands
                            someone over, it waits here for you.
                        </EmptyState>
                    ) : (
                        <>
                            <div className="mt-5" aria-label="Progress">
                                <div
                                    role="progressbar"
                                    aria-label="Cleared"
                                    aria-valuemin={0}
                                    aria-valuemax={items.length}
                                    aria-valuenow={cleared.size}
                                    className="h-1 overflow-hidden rounded-full bg-soft2"
                                >
                                    <i
                                        className="block h-full bg-acc"
                                        style={{
                                            width: `${String((cleared.size / items.length) * 100)}%`,
                                        }}
                                    />
                                </div>
                                <div className="mt-1.5 flex justify-between gap-3 text-[12.5px] text-mute">
                                    <span data-testid="needs-progress">
                                        {progressLabel(cleared.size, items.length)}
                                    </span>
                                    <span className="text-faint">
                                        Updated {timeLabel(state.updatedAt)}
                                    </span>
                                </div>
                            </div>

                            <div
                                role="tablist"
                                aria-label="Kinds"
                                className="mt-[18px] mb-1 flex gap-1 overflow-x-auto border-b border-line"
                            >
                                {tabs.map((t) => {
                                    const count =
                                        t === "all"
                                            ? waiting.length
                                            : waiting.filter((i) => i.kind === t).length;
                                    return (
                                        <button
                                            key={t}
                                            type="button"
                                            role="tab"
                                            aria-selected={tab === t}
                                            onClick={() => {
                                                setTab(t);
                                            }}
                                            className={cx(
                                                "-mb-px flex cursor-pointer items-center gap-1.5 border-0 border-b-2 bg-transparent px-2.5 pt-2 pb-2.5 text-[13.5px] whitespace-nowrap",
                                                tab === t
                                                    ? "border-ink font-medium text-ink"
                                                    : "border-transparent text-mute hover:text-ink",
                                            )}
                                        >
                                            {t === "all" ? "All" : KIND_LABELS[t]}
                                            <b className="font-mono text-xs font-medium text-faint">
                                                {count}
                                            </b>
                                        </button>
                                    );
                                })}
                            </div>

                            <div
                                className="mt-3.5 flex flex-wrap items-center gap-x-3.5 gap-y-1.5 text-[12.5px] text-mute max-md:hidden"
                                aria-label="Keyboard shortcuts"
                            >
                                <span className="flex items-center gap-1.5">
                                    <Kbd>J</Kbd>
                                    <Kbd>K</Kbd> Move
                                </span>
                                <span className="flex items-center gap-1.5">
                                    <Kbd>A</Kbd> Approve or send
                                </span>
                                <span className="flex items-center gap-1.5">
                                    <Kbd>E</Kbd> Edit
                                </span>
                                <span className="flex items-center gap-1.5">
                                    <Kbd>S</Kbd> Skip
                                </span>
                                <span className="flex items-center gap-1.5">
                                    <Kbd>O</Kbd> Open
                                </span>
                            </div>

                            {approvable.length > 1 && (tab === "all" || tab === "people") ? (
                                <div className="mt-3.5 flex flex-wrap items-center gap-3 rounded-xl border border-line px-3.5 py-2.5">
                                    <p className="m-0 flex-1 text-[13.5px] text-mute">
                                        {approvable.length} people are waiting for review. Approve
                                        them together, or go through them one by one.
                                    </p>
                                    <Button
                                        size="sm"
                                        variant="primary"
                                        busy={batch.busy}
                                        onClick={() => {
                                            approveAll().catch(() => undefined);
                                        }}
                                    >
                                        <Icon name="check" size={13} stroke={2.2} />
                                        Approve all {approvable.length}
                                    </Button>
                                </div>
                            ) : null}
                            {batch.note ? (
                                <p
                                    role={batch.note.tone === "bad" ? "alert" : "status"}
                                    className={cx(
                                        "m-0 mt-2 text-[13px]",
                                        batch.note.tone === "bad" ? "text-bad" : "text-good",
                                    )}
                                >
                                    {batch.note.text}
                                </p>
                            ) : null}

                            {waiting.length === 0 ? (
                                <p
                                    role="status"
                                    className="mt-5 mb-0 rounded-xl bg-soft px-3.5 py-3 text-[14px]"
                                >
                                    You're through everything that was waiting. New items show up
                                    here as Parley works.
                                </p>
                            ) : null}

                            <div ref={list} className="pb-6">
                                {shown.length === 0 ? (
                                    <EmptyRow
                                        icon="check"
                                        className="mt-4 rounded-xl border border-line"
                                    >
                                        Nothing in{" "}
                                        {tab === "all"
                                            ? "this list"
                                            : KIND_LABELS[tab].toLowerCase()}{" "}
                                        right now.
                                    </EmptyRow>
                                ) : (
                                    shown.map((item) => {
                                        const done = cleared.has(item.key);
                                        const title = titleOf(item);
                                        return (
                                            <div
                                                key={item.key}
                                                data-review-item={item.key}
                                                data-cleared={done || undefined}
                                                tabIndex={-1}
                                                className="mt-5 outline-none first:mt-4"
                                            >
                                                <div className="flex items-center gap-2 text-[12.5px] text-faint">
                                                    {title && item.searchId ? (
                                                        <Link
                                                            to={`/searches/${encodeURIComponent(item.searchId)}`}
                                                            tabIndex={-1}
                                                            className="truncate text-faint no-underline hover:text-ink hover:underline"
                                                        >
                                                            {title}
                                                        </Link>
                                                    ) : null}
                                                    {done ? (
                                                        <span className="ml-auto font-medium text-good">
                                                            Done
                                                        </span>
                                                    ) : null}
                                                </div>
                                                <div
                                                    className={cx(
                                                        "[&>section]:mt-1.5",
                                                        done && "opacity-70",
                                                    )}
                                                >
                                                    <ThreadCard
                                                        type={item.type}
                                                        cardRef={item.ref}
                                                    />
                                                </div>
                                            </div>
                                        );
                                    })
                                )}
                            </div>
                        </>
                    )}
                </div>
            </div>
        </CardEventsContext.Provider>
    );
}
