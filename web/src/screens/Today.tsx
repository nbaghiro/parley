/* Today (d2's home screen with Focus's centered start). The page opens on the date, a greeting,
   the morning brief in two sentences, the composer and the top of Needs you. Sending anything
   turns it into the Today conversation, with the composer floating at the bottom like a search's
   thread.

   GET /api/today says which to show (`started`), what the brief is and when it's due, all in the
   recruiter's time zone (lib/today.ts). The conversation is GET /api/turns?today=1. Parley posts
   the brief on its own each morning, so the thread is read again every TODAY_POLL_MS while the
   tab is visible, and anything new reads /api/today and the counting cards again, so a brief
   written while the page is open shows without a reload. */

import {
    useCallback,
    useEffect,
    useLayoutEffect,
    useMemo,
    useRef,
    useState,
    useSyncExternalStore,
} from "react";
import { Popover } from "radix-ui";

import { ThreadCard } from "@/cards/registry";
import { CardEventsContext, type CardEvents } from "@/cards/types";
import type { Me } from "@/lib/api/endpoints";
import { listConnections } from "@/lib/api/gmail";
import { describeError } from "@/lib/api/http";
import { cardStore } from "@/lib/cards";
import { todayQuestion } from "@/lib/format";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { autonomyLine, sendingNote } from "@/lib/rules";
import { needsOf, reloadSearches, useSearches } from "@/lib/searches";
import { useMe } from "@/lib/session";
import {
    dailyLabel,
    dayLine,
    noSummaryLine,
    promptCards,
    setupSteps,
    statsCardFor,
    type SetupStep,
    todayMode,
    useToday,
} from "@/lib/today";
import { useAttachments } from "@/thread/attachments";
import { Composer } from "@/thread/Composer";
import { Prose } from "@/thread/Prose";
import { Thread } from "@/thread/Thread";
import { useConversation } from "@/thread/useConversation";
import { Button } from "@/ui/Button";
import { Card, CardHeader } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";

/** How often the Today thread is read again for the morning summary and other posts. */
const TODAY_POLL_MS = 10_000;

const TODAY_CHIPS = ["What needs me today?", "How are my searches doing?"];

/** Cards that count what's waiting, which read again whenever something may have changed. */
function isCountCard(key: string): boolean {
    return key.startsWith("needs:") || key.startsWith("stats:");
}

export function Today({ now: fixedNow }: { now?: Date }) {
    const me = useMe();
    const searches = useSearches();
    const needs = needsOf(searches);
    const [draft, setDraft] = useState("");
    const [sendError, setSendError] = useState<string | null>(null);
    const attachments = useAttachments();
    const composer = useRef<HTMLTextAreaElement>(null);
    const scroller = useRef<HTMLDivElement>(null);
    const pinned = useRef(true);

    const { state: todayLoad, reload: reloadToday } = useToday();
    // Set once a message from this page has gone through, so the page stays the conversation
    // while /api/today is read again.
    const [startedHere, setStartedHere] = useState(false);

    const refreshCounts = useCallback(() => {
        cardStore.refresh(isCountCard);
        reloadSearches().catch(() => undefined);
        reloadToday({ quiet: true }).catch(() => undefined);
    }, [reloadToday]);

    const {
        state: convo,
        send,
        loadEarlier,
        reload,
    } = useConversation(null, {
        // Parley may have made a search from a pasted description, or changed what's waiting.
        onReplyDone: refreshCounts,
        onArrived: refreshCounts,
        pollMs: TODAY_POLL_MS,
    });

    const now = fixedNow ?? new Date();
    const connections = useConnections(me.connections);
    const setup =
        searches.status === "ready"
            ? setupSteps({ connections, rules: me.rules }, searches.searches)
            : null;
    const today = todayLoad.status === "ready" ? todayLoad.today : null;
    const mode = todayMode(
        Boolean(today?.started) || startedHere,
        convo.sending || convo.outgoing !== null,
    );
    const summary = today?.summary ?? null;
    // The needs card on the page is read again after every action, so its count is the latest.
    const needsKey = today?.needs_key ?? null;
    const needsCard = useSyncExternalStore(cardStore.subscribe, () =>
        needsKey ? cardStore.get(needsKey) : null,
    );
    const waiting =
        needsCard?.status === "ready" && needsCard.card.type === "needs"
            ? needsCard.card.total
            : (today?.needs_total ?? 0);

    const submit = useCallback(
        async (body: string, files = attachments.ready) => {
            setSendError(null);
            setDraft("");
            const putBack = attachments.take();
            pinned.current = true;
            const result = await send(body, files);
            if (result.ok) {
                setStartedHere(true);
            } else {
                setDraft(body);
                putBack();
                setSendError(result.error);
            }
        },
        [attachments, send],
    );

    const events = useMemo<CardEvents>(
        () => ({
            onActed: (card) => {
                if (card.type === "plan") reloadSearches().catch(() => undefined);
            },
        }),
        [],
    );

    // "/" puts the cursor in the composer from anywhere outside a text field.
    useEffect(() => {
        function onKey(event: KeyboardEvent) {
            if (isTypingTarget(event.target)) return;
            if (isPlainKey(event, "/")) {
                event.preventDefault();
                composer.current?.focus();
            }
        }
        window.addEventListener("keydown", onKey);
        return () => {
            window.removeEventListener("keydown", onKey);
        };
    }, []);

    useLayoutEffect(() => {
        const el = scroller.current;
        if (mode === "thread" && el && pinned.current) el.scrollTop = el.scrollHeight;
    }, [mode, convo.turns, convo.reply, convo.outgoing]);

    // The first send swaps the greeting's composer for the thread's. Focus was in the one that
    // went, so it moves to the new one rather than dropping to the page.
    const lastMode = useRef(mode);
    useLayoutEffect(() => {
        const was = lastMode.current;
        lastMode.current = mode;
        if (was === "prompt" && mode === "thread" && document.activeElement === document.body)
            composer.current?.focus();
    }, [mode]);

    const composerProps = {
        value: draft,
        onChange: (value: string) => {
            setDraft(value);
            if (sendError) setSendError(null);
        },
        onSubmit: (value: string) => {
            submit(value).catch(() => undefined);
        },
        autonomy: autonomyLine(me.rules.autonomy),
        onAttach: attachments.add,
        attachments: attachments.items,
        onRemoveAttachment: attachments.remove,
        busy: convo.sending,
    };

    const sendAlert = sendError ? (
        <p
            role="alert"
            className="m-0 mb-2 rounded-[10px] border border-line bg-card px-3 py-2 text-[13px] text-bad"
        >
            {sendError}
        </p>
    ) : null;

    const actions = (
        <>
            <WeekButton userId={me.user.id} />
            <Link
                to="/settings"
                className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-[5px] text-[13px] font-medium text-mute no-underline hover:bg-soft2 hover:text-ink max-md:hidden"
            >
                <Icon name="calendar" size={14} />
                {dailyLabel(me.rules.brief_at)}
            </Link>
        </>
    );

    return (
        <CardEventsContext.Provider value={events}>
            <TopBar
                parts={["Today", mode === "prompt" ? "Morning brief" : "Conversation"]}
                need={needs}
                actions={actions}
            />
            {mode === "prompt" ? (
                <div className="flex-1 overflow-auto">
                    <div className="mx-auto max-w-[720px] px-6 pt-[12vh] pb-24 max-md:px-4 max-md:pt-8">
                        <div
                            className="min-h-[1.4em] text-center text-[13px] text-faint"
                            data-testid="today-date"
                        >
                            {today ? dayLine(today.date) : null}
                        </div>
                        <h1 className="mx-0 mt-2.5 mb-4 text-center font-prose text-[44px] leading-[1.1] font-normal tracking-[-0.02em] max-md:text-[34px]">
                            {todayQuestion(me.user.name, me.user.email)}
                        </h1>

                        <div
                            className="mx-auto mb-[26px] max-w-[60ch] text-center"
                            data-testid="today-summary"
                        >
                            {todayLoad.status === "loading" ? (
                                <div
                                    aria-busy="true"
                                    aria-label="Loading the summary"
                                    className="flex flex-col items-center gap-2 pt-1"
                                >
                                    <div className="h-2.5 w-[70%] animate-pulse rounded-[5px] bg-soft2" />
                                    <div className="h-2.5 w-[52%] animate-pulse rounded-[5px] bg-soft2" />
                                </div>
                            ) : todayLoad.status === "failed" ? (
                                <div className="flex flex-col items-center gap-2">
                                    <p role="alert" className="m-0 text-[14px] text-mute">
                                        {describeError(
                                            todayLoad.error,
                                            "Today's summary couldn't be loaded.",
                                        )}
                                    </p>
                                    <Button
                                        size="sm"
                                        onClick={() => {
                                            reloadToday().catch(() => undefined);
                                        }}
                                    >
                                        Try again
                                    </Button>
                                </div>
                            ) : summary?.body.trim() ? (
                                <div className="[&_.prose-parley]:text-center [&_.prose-parley]:text-mute">
                                    <Prose text={summary.body} />
                                    {needsCard?.status === "ready" && waiting === 0 ? (
                                        <p className="m-0 mt-2 text-[14px] text-mute">
                                            Everything from this morning is done.
                                        </p>
                                    ) : null}
                                </div>
                            ) : today ? (
                                <p className="m-0 text-[14px] text-mute">
                                    {noSummaryLine({ ...today, needs_total: waiting }, now)}
                                </p>
                            ) : null}
                        </div>

                        {sendAlert}
                        <Composer
                            ref={composer}
                            big
                            {...composerProps}
                            placeholder="Describe a role, ask about a search, or give an instruction"
                        />

                        {setup ? <SetupChecklist steps={setup} /> : null}

                        {todayLoad.status !== "loading" ? (
                            <div className="mt-[22px]">
                                {promptCards(summary, me.user.id).map((c) => (
                                    <ThreadCard
                                        key={`${c.type}:${c.ref}`}
                                        type={c.type}
                                        cardRef={c.ref}
                                    />
                                ))}
                            </div>
                        ) : null}
                    </div>
                </div>
            ) : (
                <div className="relative flex min-h-0 flex-1 flex-col">
                    <h1 className="sr-only">Today</h1>
                    <div
                        ref={scroller}
                        className="flex-1 overflow-auto"
                        onScroll={(e) => {
                            const el = e.currentTarget;
                            pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
                        }}
                    >
                        <div className="mx-auto max-w-column px-6 pt-5 pb-[240px] max-md:px-4">
                            {convo.status === "failed" ? (
                                <div className="mb-4 flex items-center gap-3 rounded-[10px] border border-line bg-card px-3 py-2">
                                    <p role="alert" className="m-0 flex-1 text-[13.5px] text-mute">
                                        {describeError(
                                            convo.error,
                                            "Today's conversation couldn't be loaded.",
                                        )}
                                    </p>
                                    <Button size="sm" onClick={() => reload()}>
                                        Try again
                                    </Button>
                                </div>
                            ) : null}
                            <Thread
                                turns={convo.turns}
                                recruiterName={me.user.name}
                                outgoing={convo.outgoing}
                                reply={convo.reply}
                                sending={convo.sending}
                                hasEarlier={convo.hasEarlier}
                                loadingEarlier={convo.loadingEarlier}
                                earlierError={convo.earlierError}
                                onLoadEarlier={() => {
                                    loadEarlier().catch(() => undefined);
                                }}
                                now={now}
                            />
                        </div>
                    </div>
                    <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-[linear-gradient(to_bottom,transparent,var(--bg)_30px)] px-6 pt-9 pb-[18px] max-md:px-3">
                        <div className="pointer-events-auto mx-auto max-w-column">
                            {sendAlert}
                            <Composer
                                ref={composer}
                                {...composerProps}
                                placeholder="Ask Parley, or paste a job description to start a search"
                                chips={convo.sending ? [] : TODAY_CHIPS}
                            />
                            <p className="mt-2 mb-0 text-center text-[11.5px] text-faint">
                                {sendingNote(me.rules.autonomy)}
                            </p>
                        </div>
                    </div>
                </div>
            )}
        </CardEventsContext.Provider>
    );
}

/** The recruiter's connections, read again on arrival: Gmail connected from Settings since the
    session was read isn't in `me` yet. */
function useConnections(initial: Me["connections"]): Me["connections"] {
    const [connections, setConnections] = useState(initial);
    useEffect(() => {
        let live = true;
        listConnections().then(
            (rows) => {
                if (live) setConnections(rows);
            },
            () => undefined,
        );
        return () => {
            live = false;
        };
    }, []);
    return connections;
}

/** What a new account needs before Parley can send, each step ticked off once it's done and
    linking to where it's done. Today leaves it out once every step is done. */
function SetupChecklist({ steps }: { steps: SetupStep[] }) {
    const done = steps.filter((s) => s.done).length;
    return (
        <Card label="Get set up" className="mt-[22px]">
            <CardHeader
                icon={<Icon name="sparkle" size={14} />}
                title="Get set up"
                sub={`${String(done)} of ${String(steps.length)} done`}
            />
            <ul className="m-0 list-none border-t border-line p-0">
                {steps.map((step) => (
                    <li
                        key={step.key}
                        className="flex items-start gap-3 border-b border-line px-4 py-3 last:border-b-0"
                    >
                        <span
                            aria-hidden="true"
                            className={cx(
                                "mt-px flex size-[18px] shrink-0 items-center justify-center rounded-full border",
                                step.done
                                    ? "border-good bg-good text-card"
                                    : "border-line2 bg-card text-transparent",
                            )}
                        >
                            <Icon name="check" size={11} />
                        </span>
                        <div className="min-w-0 flex-1">
                            <Link
                                to={step.to}
                                className={cx(
                                    "text-[14px] font-medium no-underline hover:underline",
                                    step.done ? "text-mute line-through" : "text-ink",
                                )}
                            >
                                {step.title}
                            </Link>
                            <span className="sr-only">{step.done ? ", done" : ", to do"}</span>
                            <p className="m-0 mt-0.5 text-[13px] text-mute">{step.detail}</p>
                        </div>
                    </li>
                ))}
            </ul>
        </Card>
    );
}

/** "This week": the pipeline across every search, in a popover under the top bar. */
function WeekButton({ userId }: { userId: string }) {
    const stats = statsCardFor(userId);
    return (
        <Popover.Root>
            <Popover.Trigger asChild>
                <Button variant="ghost" size="sm">
                    <Icon name="chart" size={14} />
                    This week
                </Button>
            </Popover.Trigger>
            <Popover.Portal>
                <Popover.Content
                    align="end"
                    sideOffset={6}
                    aria-label="This week"
                    className="z-40 w-[440px] max-w-[calc(100vw-24px)] rounded-2xl border border-line bg-card px-3 pb-3 text-ink shadow-pop outline-none"
                >
                    <ThreadCard type={stats.type} cardRef={stats.ref} />
                </Popover.Content>
            </Popover.Portal>
        </Popover.Root>
    );
}
