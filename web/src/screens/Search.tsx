/* A search (d2's search screen): a header with the status line ("Running · 18 in outreach · next
   send tomorrow 9:00 AM"), the pipeline strip and the autonomy level, with Pause, Resume and Close.
   Below it a small switch picks the view:

   - Thread: the conversation with Parley about the role, including what Parley posts on its own
     (a sourcing round, a hand-off, a suggestion), with the composer floating at the bottom. A
     message handed over from New search is sent as soon as the thread opens.
   - Pipeline: the search's people by stage, each opening the person sheet.
   - Plan: the plan card, with the brief, the rubric, the sequence and the search's own rules.

   The view lives in the URL (`?view=pipeline&stage=contacted`), so a link can open it. */

import {
    useCallback,
    useEffect,
    useEffectEvent,
    useLayoutEffect,
    useMemo,
    useRef,
    useState,
    type ReactNode,
} from "react";
import { Popover } from "radix-ui";

import { ThreadCard } from "@/cards/registry";
import { CardEventsContext, type CardEvents } from "@/cards/types";
import {
    closeSearch,
    getSearch,
    pauseSearch,
    resumeSearch,
    setSearchRules,
    type Search as SearchRow,
} from "@/lib/api/conversation";
import { ApiError, describeError } from "@/lib/api/http";
import { cardShowsSearch, cardStore, changedByReply } from "@/lib/cards";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { takePendingMessage } from "@/lib/pending";
import { PIPELINE_STRIP, parseFilter, type StageFilter } from "@/lib/peopleView";
import { navigate, useLocation } from "@/lib/router";
import { AUTONOMY, AUTONOMY_LABELS, autonomyLine, type Autonomy } from "@/lib/rules";
import { STATUS_WORD, reloadSearches, useSearches } from "@/lib/searches";
import { useMe } from "@/lib/session";
import { useAttachments } from "@/thread/attachments";
import { Composer } from "@/thread/Composer";
import { Thread } from "@/thread/Thread";
import { useConversation } from "@/thread/useConversation";
import { Button } from "@/ui/Button";
import { EmptyState } from "@/ui/EmptyState";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";
import { NotFound } from "@/screens/NotFound";

import { PeopleList } from "./PeopleList";

/** How often a search's thread is read for what Parley posts on its own or writes in another tab. */
const THREAD_POLL_MS = 3000;

type SearchView = "thread" | "pipeline" | "plan";
const VIEWS: readonly SearchView[] = ["thread", "pipeline", "plan"];
const VIEW_LABEL: Record<SearchView, string> = {
    thread: "Thread",
    pipeline: "Pipeline",
    plan: "Plan",
};

function parseView(value: string | null): SearchView {
    return value === "pipeline" || value === "plan" ? value : "thread";
}

type SearchState =
    | { status: "loading" }
    | { status: "failed"; error: unknown }
    | { status: "ready"; search: SearchRow };

/** Suggestions under the composer. The fit-line one starts from the search's own line: a draft
    is offered a higher bar, a running search a lower one. A suggestion the plan's guidance already
    holds isn't offered again. */
function chipsFor(
    status: SearchRow["status"],
    line: number | null,
    guidance: readonly string[],
): string[] {
    const plain = (text: string) => text.trim().replace(/\.$/, "").toLowerCase();
    const held = new Set(guidance.map(plain));
    return chipsByStatus(status, line).filter((chip) => !held.has(plain(chip)));
}

function chipsByStatus(status: SearchRow["status"], line: number | null): string[] {
    const fit = (verb: string, to: number) =>
        line !== null && to >= 0 && to <= 100 ? [`${verb} the fit line to ${String(to)}`] : [];
    switch (status) {
        case "draft":
            return [
                "Make it remote anywhere in Canada",
                ...fit("Raise", (line ?? 0) + 5),
                "Never mention the salary range",
            ];
        case "running":
            return [
                "What happened overnight?",
                "Find more people like the ones I approved",
                ...fit("Lower", (line ?? 0) - 5),
            ];
        case "paused":
            return ["What's waiting while this is paused?"];
        case "closed":
            return [];
    }
}

export function Search({ id }: { id: string }) {
    const [state, setState] = useState<SearchState>({ status: "loading" });
    // Only the newest read or change is shown, so a slow read can't undo a Pause on screen.
    const latest = useRef(0);

    const load = useCallback(() => {
        const request = ++latest.current;
        getSearch(id).then(
            (search) => {
                if (request === latest.current) setState({ status: "ready", search });
            },
            (error: unknown) => {
                if (request === latest.current)
                    setState((s) => (s.status === "ready" ? s : { status: "failed", error }));
            },
        );
    }, [id]);

    const show = useCallback((search: SearchRow) => {
        latest.current++;
        setState({ status: "ready", search });
    }, []);

    // The screen is keyed on the id (App.tsx), so a new search starts from "loading".
    useEffect(() => {
        load();
    }, [load]);

    if (
        state.status === "failed" &&
        state.error instanceof ApiError &&
        (state.error.status === 404 || state.error.status === 422)
    ) {
        return (
            <NotFound title="Search not found">
                There's no search at this address. It may belong to another account.
            </NotFound>
        );
    }
    return <SearchPage id={id} state={state} show={show} reloadSearch={load} />;
}

function SearchPage({
    id,
    state,
    show,
    reloadSearch,
}: {
    id: string;
    state: SearchState;
    show: (search: SearchRow) => void;
    reloadSearch: () => void;
}) {
    const me = useMe();
    const location = useLocation();
    const searches = useSearches();
    const summary = searches.searches.find((s) => s.id === id);
    const search = state.status === "ready" ? state.search : null;
    const title = search?.title ?? summary?.title ?? "Search";
    const status = search?.status ?? summary?.status ?? null;
    const view = parseView(location.search.get("view"));
    const stage = parseFilter(location.search.get("stage"));

    const [draft, setDraft] = useState("");
    const [sendError, setSendError] = useState<string | null>(null);
    const [busy, setBusy] = useState<string | null>(null);
    const [actionError, setActionError] = useState<string | null>(null);
    // The header folds into the top bar, as in the product videos: "Title · Live" with a chevron
    // that opens the status, pipeline, view switch, autonomy and controls.
    const [menu, setMenu] = useState(false);
    const attachments = useAttachments();
    const composer = useRef<HTMLTextAreaElement>(null);
    const scroller = useRef<HTMLDivElement>(null);
    const column = useRef<HTMLDivElement>(null);
    const pinned = useRef(true);
    // Following the bottom as content grows lasts until the recruiter touches the thread (so
    // opening a section editor doesn't scroll it away) and starts again when they send.
    const follow = useRef(true);

    const go = useCallback(
        (next: { view?: SearchView; stage?: StageFilter }) => {
            const params = new URLSearchParams(location.search);
            const v = next.view ?? view;
            if (v === "thread") params.delete("view");
            else params.set("view", v);
            const s = next.stage ?? (next.view && next.view !== "pipeline" ? "all" : stage);
            if (s === "all" || v !== "pipeline") params.delete("stage");
            else params.set("stage", s);
            const query = params.toString();
            navigate(`/searches/${encodeURIComponent(id)}${query ? `?${query}` : ""}`, {
                replace: true,
            });
        },
        [id, location.search, view, stage],
    );

    const refreshAround = useCallback(() => {
        reloadSearch();
        reloadSearches().catch(() => undefined);
    }, [reloadSearch]);

    const {
        state: convo,
        send,
        loadEarlier,
        reload,
    } = useConversation(id, {
        onReplyDone: (shown) => {
            // Parley may have changed the brief, the rules or the people from chat: every card about
            // this search, the header and the sidebar read again.
            cardStore.refresh((key) => changedByReply(key, id, shown));
            refreshAround();
        },
        // Parley posted on its own (a round, a hand-off, a suggestion), or a reply from another tab
        // arrived or filled in: the cards about this search and the counts read again.
        onArrived: () => {
            cardStore.refresh((key) => cardShowsSearch(key, id) || key.startsWith("needs:"));
            refreshAround();
        },
        pollMs: THREAD_POLL_MS,
    });

    const submit = useCallback(
        async (body: string, files = attachments.ready) => {
            setSendError(null);
            setDraft("");
            const putBack = attachments.take();
            pinned.current = true;
            follow.current = true;
            const result = await send(body, files);
            if (!result.ok) {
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
                if (
                    card.type === "plan" ||
                    card.type === "proposal" ||
                    card.ref.startsWith("search:")
                )
                    refreshAround();
            },
        }),
        [refreshAround],
    );

    const sendPending = useEffectEvent(() => {
        const message = takePendingMessage(id);
        if (message) submit(message.body, message.files).catch(() => undefined);
    });

    // A first message handed over from New search. The timer lets StrictMode's mount, unmount and
    // mount settle, so the stream starts once and isn't aborted by the first unmount.
    useEffect(() => {
        const timer = setTimeout(sendPending, 0);
        return () => {
            clearTimeout(timer);
        };
    }, [id]);

    // "/" puts the cursor in the composer from anywhere outside a text field.
    useEffect(() => {
        function onKey(event: KeyboardEvent) {
            if (isTypingTarget(event.target)) return;
            if (isPlainKey(event, "/") && view === "thread") {
                event.preventDefault();
                composer.current?.focus();
            }
        }
        window.addEventListener("keydown", onKey);
        return () => {
            window.removeEventListener("keydown", onKey);
        };
    }, [view]);

    // Keep the newest turn in view while the recruiter is at the bottom, including when cards
    // finish loading and the thread grows under them.
    useLayoutEffect(() => {
        const el = scroller.current;
        if (el && pinned.current && view === "thread") el.scrollTop = el.scrollHeight;
    }, [convo.turns, convo.reply, convo.outgoing, convo.status, view]);
    useEffect(() => {
        const el = scroller.current;
        const inner = column.current;
        if (!el || !inner || typeof ResizeObserver === "undefined" || view !== "thread") return;
        const observer = new ResizeObserver(() => {
            if (follow.current && pinned.current) el.scrollTop = el.scrollHeight;
        });
        observer.observe(inner);
        return () => {
            observer.disconnect();
        };
    }, [view]);

    async function change(
        verb: string,
        call: () => Promise<SearchRow>,
        failed: string,
    ): Promise<boolean> {
        setBusy(verb);
        setActionError(null);
        try {
            show(await call());
            cardStore.refresh((key) => cardShowsSearch(key, id) || key.startsWith("needs:"));
            reloadSearches().catch(() => undefined);
            return true;
        } catch (error) {
            setActionError(describeError(error, failed));
            return false;
        } finally {
            setBusy(null);
        }
    }

    const run = (verb: string, call: () => Promise<SearchRow>, failed: string) => () => {
        change(verb, call, failed).catch(() => undefined);
    };

    const actions =
        me.user.paused_at && status === "running" ? (
            <span className="text-[12.5px] text-mute">
                Everything is paused.{" "}
                <Link to="/rules" className="font-medium text-ink underline">
                    Resume it on Ground rules
                </Link>
            </span>
        ) : status === "running" ? (
            <Button
                variant="ghost"
                size="sm"
                busy={busy === "pause"}
                onClick={run(
                    "pause",
                    () => pauseSearch(id),
                    "The search couldn't be paused. Try again.",
                )}
            >
                <Icon name="pause" size={13} />
                Pause
            </Button>
        ) : status === "paused" ? (
            <Button
                variant="ghost"
                size="sm"
                busy={busy === "resume"}
                onClick={run(
                    "resume",
                    () => resumeSearch(id),
                    "The search couldn't be resumed. Try again.",
                )}
            >
                <Icon name="play" size={13} />
                Resume
            </Button>
        ) : status === "draft" && search ? (
            <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                    go({ view: "plan" });
                }}
            >
                <Icon name="layers" size={13} />
                Open the plan
            </Button>
        ) : null;

    const controls = (
        <>
            {actions}
            {status && status !== "closed" && search ? (
                <CloseSearch
                    busy={busy === "close"}
                    onClose={(reason) =>
                        change(
                            "close",
                            () => closeSearch(id, reason),
                            "The search couldn't be closed. Try again.",
                        )
                    }
                />
            ) : null}
        </>
    );

    const empty =
        convo.status === "ready" && convo.turns.length === 0 && !convo.outgoing && !convo.reply;

    return (
        <CardEventsContext.Provider value={events}>
            <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
                <TopBar
                    parts={[
                        title,
                        ...(status ? [STATUS_WORD[status]] : []),
                        ...(view === "thread" ? [] : [VIEW_LABEL[view]]),
                    ]}
                    onChip={() => {
                        setMenu((m) => !m);
                    }}
                    chipExpanded={menu}
                    chipLabel="About this search"
                />
                <h1 className="sr-only">{title}</h1>
                {menu ? (
                    <SearchMenu
                        onClose={() => {
                            setMenu(false);
                        }}
                    >
                        <SearchHeader
                            search={search}
                            view={view}
                            onView={(v) => {
                                setMenu(false);
                                go({ view: v });
                            }}
                            onStage={(s) => {
                                setMenu(false);
                                go({ view: "pipeline", stage: s });
                            }}
                            onAutonomy={(autonomy) =>
                                change(
                                    "autonomy",
                                    () => setSearchRules(id, { autonomy }),
                                    "The autonomy level couldn't be changed. Try again.",
                                )
                            }
                            autonomyBusy={busy === "autonomy"}
                            defaultAutonomy={me.rules.autonomy}
                            controls={controls}
                        />
                    </SearchMenu>
                ) : null}
                {actionError ? (
                    <p
                        role="alert"
                        className="mx-auto m-0 w-full max-w-column px-6 text-[13px] text-bad"
                    >
                        {actionError}
                    </p>
                ) : null}

                {view === "pipeline" ? (
                    <div className="flex-1 overflow-auto">
                        <div className="mx-auto max-w-column px-6 pt-3 pb-24 max-md:px-4">
                            <PeopleList
                                searchId={id}
                                filter={stage}
                                onFilter={(s) => {
                                    go({ view: "pipeline", stage: s });
                                }}
                            />
                        </div>
                    </div>
                ) : view === "plan" ? (
                    <div className="flex-1 overflow-auto">
                        <div className="mx-auto max-w-column px-6 pt-1 pb-24 max-md:px-4">
                            <ThreadCard type="plan" cardRef={`search:${id}`} />
                        </div>
                    </div>
                ) : (
                    <>
                        <div
                            ref={scroller}
                            className="app-thread flex-1 overflow-auto"
                            onPointerDown={() => (follow.current = false)}
                            onWheel={() => (follow.current = false)}
                            onTouchMove={() => (follow.current = false)}
                            onScroll={(e) => {
                                const el = e.currentTarget;
                                pinned.current =
                                    el.scrollHeight - el.scrollTop - el.clientHeight < 80;
                            }}
                        >
                            <div
                                ref={column}
                                className="mx-auto max-w-column px-6 pt-3 pb-[240px] max-md:px-4"
                            >
                                {convo.status === "loading" && convo.turns.length === 0 ? (
                                    <div aria-busy="true" className="pt-6">
                                        <p className="m-0 mb-4 text-center text-[13px] text-faint">
                                            Loading the conversation.
                                        </p>
                                        <div className="h-2.5 w-[60%] animate-pulse rounded-[5px] bg-soft2" />
                                        <div className="mt-3 h-2.5 w-[86%] animate-pulse rounded-[5px] bg-soft2" />
                                        <div className="mt-3 h-2.5 w-[72%] animate-pulse rounded-[5px] bg-soft2" />
                                    </div>
                                ) : convo.status === "failed" ? (
                                    <div className="flex flex-col items-center gap-3 pt-[10vh] text-center">
                                        <p
                                            role="alert"
                                            className="m-0 max-w-[48ch] text-[14px] text-mute"
                                        >
                                            {describeError(
                                                convo.error,
                                                "The conversation couldn't be loaded.",
                                            )}
                                        </p>
                                        <Button size="sm" onClick={() => reload()}>
                                            Try again
                                        </Button>
                                    </div>
                                ) : empty ? (
                                    <EmptyState
                                        icon="layers"
                                        title="Plan"
                                        status="Not started"
                                        rowIcon="file"
                                        className="mt-[6vh]"
                                        lead="Nothing here yet."
                                    >
                                        Paste the job description below or attach the PDF, and
                                        Parley will reply with a plan you can change before anything
                                        runs.
                                    </EmptyState>
                                ) : (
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
                                    />
                                )}
                            </div>
                        </div>
                        <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-[linear-gradient(to_bottom,transparent,var(--bg)_30px)] px-6 pt-9 pb-[18px] max-md:px-3">
                            <div className="pointer-events-auto mx-auto max-w-column">
                                {sendError ? (
                                    <p
                                        role="alert"
                                        className="m-0 mb-2 rounded-[10px] border border-line bg-card px-3 py-2 text-[13px] text-bad"
                                    >
                                        {sendError}
                                    </p>
                                ) : null}
                                <Composer
                                    ref={composer}
                                    value={draft}
                                    onChange={(v) => {
                                        setDraft(v);
                                        if (sendError) setSendError(null);
                                    }}
                                    onSubmit={(v) => {
                                        submit(v).catch(() => undefined);
                                    }}
                                    placeholder={
                                        status === "draft" || empty
                                            ? "Reply to adjust the plan"
                                            : status === "running"
                                              ? "Ask Parley, or paste a LinkedIn profile to add someone"
                                              : "Ask Parley or give an instruction"
                                    }
                                    autonomy={autonomyLine(
                                        search?.effective.autonomy ?? me.rules.autonomy,
                                    )}
                                    chips={
                                        status && convo.turns.length > 0 && !convo.sending
                                            ? chipsFor(
                                                  status,
                                                  search?.brief.line.value ?? null,
                                                  search?.brief.guidance.value ?? [],
                                              )
                                            : []
                                    }
                                    onAttach={attachments.add}
                                    attachments={attachments.items}
                                    onRemoveAttachment={attachments.remove}
                                    busy={convo.sending}
                                />
                            </div>
                        </div>
                    </>
                )}
            </div>
        </CardEventsContext.Provider>
    );
}

/** The top bar's menu: a card under the title chip, closed by Escape or a click outside. */
function SearchMenu({ onClose, children }: { onClose: () => void; children: ReactNode }) {
    useEffect(() => {
        const onKey = (e: KeyboardEvent) => {
            if (e.key === "Escape") onClose();
        };
        window.addEventListener("keydown", onKey);
        return () => {
            window.removeEventListener("keydown", onKey);
        };
    }, [onClose]);
    return (
        <>
            <button
                type="button"
                aria-label="Close search menu"
                tabIndex={-1}
                className="fixed inset-0 z-30 cursor-default border-0 bg-transparent"
                onClick={onClose}
            />
            <div
                role="dialog"
                aria-label="About this search"
                className="absolute top-[50px] left-5 z-40 w-[min(640px,calc(100%-40px))] rounded-2xl border border-line bg-card p-4 shadow-pop max-md:left-2 max-md:w-[calc(100%-16px)]"
            >
                {children}
            </div>
        </>
    );
}

/** The autonomy picker's value for dropping the search's own level and following the account's. */
const FOLLOW_DEFAULT = "default";

/** The status line, the pipeline strip, the autonomy level and the view switch. */
function SearchHeader({
    search,
    view,
    onView,
    onStage,
    onAutonomy,
    autonomyBusy,
    defaultAutonomy,
    controls,
}: {
    controls: ReactNode;
    search: SearchRow | null;
    view: SearchView;
    onView: (view: SearchView) => void;
    onStage: (stage: StageFilter) => void;
    onAutonomy: (autonomy: Autonomy | null) => Promise<boolean>;
    autonomyBusy: boolean;
    defaultAutonomy: Autonomy;
}) {
    const own = search?.rules.autonomy ?? null;
    return (
        <div className="w-full" data-testid="search-header">
            <div className="flex items-start gap-2">
                <p className="m-0 min-w-0 flex-1 text-[13.5px] text-mute" data-testid="status-line">
                    {search ? search.status_line : "\u00a0"}
                </p>
                <span className="-mt-1 flex flex-none items-center gap-1">{controls}</span>
            </div>
            {search && search.status !== "draft" ? (
                <ol
                    aria-label="Pipeline"
                    className="m-0 mt-2.5 grid list-none grid-cols-6 overflow-hidden rounded-xl border border-line p-0 max-sm:grid-cols-3"
                >
                    {PIPELINE_STRIP.map((step) => (
                        <li
                            key={step.key}
                            className="border-l border-line first:border-l-0 max-sm:[&:nth-child(4)]:border-l-0 max-sm:[&:nth-child(n+4)]:border-t"
                        >
                            <button
                                type="button"
                                onClick={() => {
                                    onStage(step.filter);
                                }}
                                className="flex w-full cursor-pointer flex-col items-start border-0 bg-card px-2.5 py-2 text-left hover:bg-soft"
                            >
                                <b className="font-mono text-[15px] font-medium text-ink">
                                    {search.pipeline[step.key]}
                                </b>
                                <span className="text-[11.5px] text-mute">{step.label}</span>
                            </button>
                        </li>
                    ))}
                </ol>
            ) : null}
            <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-2">
                <div
                    role="tablist"
                    aria-label="View"
                    className="inline-flex rounded-lg bg-soft p-0.5"
                >
                    {VIEWS.map((v) => (
                        <button
                            key={v}
                            type="button"
                            role="tab"
                            aria-selected={view === v}
                            onClick={() => {
                                onView(v);
                            }}
                            className={cx(
                                "cursor-pointer rounded-md border-0 px-2.5 py-1 text-[12.5px]",
                                view === v
                                    ? "bg-card font-medium text-ink shadow-[0_0_0_1px_var(--line)]"
                                    : "bg-transparent text-mute hover:text-ink",
                            )}
                        >
                            {VIEW_LABEL[v]}
                        </button>
                    ))}
                </div>
                {search ? (
                    <label className="ml-auto flex items-center gap-1.5 text-[12.5px] text-mute">
                        <Icon name="shield" size={13} />
                        <span>Autonomy</span>
                        <select
                            aria-label="Autonomy for this search"
                            value={search.effective.autonomy}
                            disabled={autonomyBusy || search.status === "closed"}
                            onChange={(e) => {
                                const value = e.target.value;
                                const autonomy =
                                    value === FOLLOW_DEFAULT
                                        ? null
                                        : AUTONOMY.find((a) => a.id === value)?.id;
                                if (autonomy !== undefined)
                                    onAutonomy(autonomy).catch(() => undefined);
                            }}
                            className="cursor-pointer rounded-md border border-line bg-card px-1.5 py-[3px] text-[12.5px] text-ink"
                        >
                            {AUTONOMY.map((a) => (
                                <option key={a.id} value={a.id}>
                                    {a.label}
                                    {a.id === defaultAutonomy ? " (your default)" : ""}
                                </option>
                            ))}
                            {own !== null ? (
                                <option value={FOLLOW_DEFAULT}>Use my default</option>
                            ) : null}
                        </select>
                    </label>
                ) : null}
            </div>
            {search?.status === "closed" ? (
                <p className="m-0 mt-2 text-[12.5px] text-mute">
                    Closed{search.closed_reason ? ` as ${search.closed_reason}` : ""}. Every
                    sequence has stopped. Its people stay readable here.
                </p>
            ) : null}
            <span className="sr-only">
                {search ? `Autonomy: ${AUTONOMY_LABELS[search.effective.autonomy]}` : ""}
            </span>
        </div>
    );
}

/** Close the search as filled or cancelled. Parley stops every sequence and proposes a closing
    note to the people still in conversation. */
function CloseSearch({
    busy,
    onClose,
}: {
    busy: boolean;
    onClose: (reason: "filled" | "cancelled") => Promise<boolean>;
}) {
    const [open, setOpen] = useState(false);
    return (
        <Popover.Root open={open} onOpenChange={setOpen}>
            <Popover.Trigger asChild>
                <Button variant="ghost" size="sm" busy={busy}>
                    Close
                </Button>
            </Popover.Trigger>
            <Popover.Portal>
                <Popover.Content
                    align="end"
                    sideOffset={6}
                    aria-label="Close this search"
                    className="z-40 w-[300px] max-w-[calc(100vw-24px)] rounded-2xl border border-line bg-card p-3.5 text-ink shadow-pop outline-none"
                >
                    <p className="m-0 mb-3 text-[13px] text-mute">
                        Closing stops every sequence in this search. Parley then suggests a short
                        closing note for people still in conversation, which you can accept or
                        dismiss.
                    </p>
                    <div className="flex flex-col gap-2">
                        {(["filled", "cancelled"] as const).map((reason) => (
                            <Button
                                key={reason}
                                size="sm"
                                variant={reason === "filled" ? "primary" : "default"}
                                onClick={() => {
                                    onClose(reason)
                                        .then((ok) => {
                                            if (ok) setOpen(false);
                                        })
                                        .catch(() => undefined);
                                }}
                            >
                                {reason === "filled"
                                    ? "The role is filled"
                                    : "The search is cancelled"}
                            </Button>
                        ))}
                    </div>
                </Popover.Content>
            </Popover.Portal>
        </Popover.Root>
    );
}
