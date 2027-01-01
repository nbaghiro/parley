/* Ground rules (d2's control screen): Pause everything, the default autonomy level, how many
   people each search keeps in outreach and the sequence they get, which replies Parley answers
   alone, when a conversation is handed over, the daily limit and quiet hours, companies and
   domains to leave out, the never-contact list, the Gmail it sends from, and recent decisions.
   The rules save together through PUT /api/settings; a search can override autonomy, target,
   sequence, answers and hand-offs on its own plan. Pause, the never-contact list and Gmail
   save as soon as they change. */

import { useCallback, useEffect, useId, useState } from "react";

import { AnswersPicker, AutonomyPicker, SequenceFields } from "@/cards/RuleFields";
import { getUsage, pauseEverything, resumeEverything, type Usage } from "@/lib/api/endpoints";
import { describeError } from "@/lib/api/http";
import { getDecisions, type Decision } from "@/lib/decisions";
import { TIME_ZONES, quietHoursLength } from "@/lib/rules";
import { reloadSearches } from "@/lib/searches";
import { useMe, useSession } from "@/lib/session";
import { useRulesForm } from "@/lib/useRulesForm";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { EmptyRow } from "@/ui/EmptyState";
import { FormNote, inputClass } from "@/ui/Field";
import { Icon } from "@/ui/Icon";
import { Pill } from "@/ui/Pill";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";

import { GmailConnection } from "./GmailConnection";
import { NeverContactList } from "./NeverContact";
import { Section, Sentence, inlineInput } from "./RulesParts";

/** How many decisions show at first, and how many more each Show older adds. */
const DECISIONS_SHOWN = 8;

function lines(text: string): string[] {
    return text.split("\n");
}

export function GroundRules() {
    const rules = useRulesForm({
        owns: [
            "autonomy",
            "target",
            "sequence",
            "answers",
            "handoff",
            "daily_limit",
            "quiet_hours",
            "exclude",
            "credits",
        ],
        checks: [
            "daily_limit",
            "quiet_from",
            "quiet_to",
            "tz",
            "handoff",
            "target",
            "sequence",
            "exclude",
        ],
        notes: {
            saved: "Your rules are saved. They apply from the next action.",
            invalid: "Some rules need a fix before they can be saved.",
            failed: "Your rules couldn't be saved. Try again.",
        },
    });
    const { form, errors, update } = rules;
    const usage = useUsage();
    const [newRule, setNewRule] = useState("");
    const [targetText, setTargetText] = useState(String(form.target));
    // The rules read from the API after mount can bring a different target than /api/me had.
    const [seenTarget, setSeenTarget] = useState(form.target);
    if (form.target !== seenTarget) {
        setSeenTarget(form.target);
        if (Number(targetText) !== form.target) setTargetText(String(form.target));
    }
    // Stable keys for the hand-off rule inputs, so removing one doesn't move another's focus or text.
    const [ruleKeys, setRuleKeys] = useState(() => ({
        keys: form.handoff.map((_, i) => i),
        next: form.handoff.length,
    }));
    if (ruleKeys.keys.length !== form.handoff.length) {
        setRuleKeys((k) => ({
            keys: form.handoff.map((_, i) => k.next + i),
            next: k.next + form.handoff.length,
        }));
    }
    const ids = {
        limit: useId(),
        from: useId(),
        to: useId(),
        tz: useId(),
        add: useId(),
        target: useId(),
        companies: useId(),
        domains: useId(),
    };

    function addRule() {
        const text = newRule.trim();
        if (!text) return;
        update((r) => ({ ...r, handoff: [...r.handoff, text] }));
        setRuleKeys((k) => ({ keys: [...k.keys, k.next], next: k.next + 1 }));
        setNewRule("");
    }

    function removeRule(index: number) {
        update((r) => ({ ...r, handoff: r.handoff.filter((_, k) => k !== index) }));
        setRuleKeys((k) => ({ ...k, keys: k.keys.filter((_, j) => j !== index) }));
    }

    const saveButton = (
        <Button
            variant="primary"
            size="sm"
            onClick={() => {
                rules
                    .save()
                    .then((saved) => (saved ? usage.reload(true) : undefined))
                    .catch(() => undefined);
            }}
            busy={rules.saving}
            disabled={!rules.dirty}
        >
            {rules.saving ? "Saving" : "Save changes"}
        </Button>
    );
    const quietSpan =
        errors.quiet_from || errors.quiet_to
            ? null
            : quietHoursLength(form.quiet_hours.from, form.quiet_hours.to);

    return (
        <>
            <TopBar parts={["Ground rules"]} />
            <div className="flex-1 overflow-auto">
                <div className="mx-auto max-w-[720px] px-6 pt-5 pb-28 max-md:px-4">
                    <h1 className="mt-3 mb-2 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">
                        Ground rules
                    </h1>
                    <p className="m-0 mb-2 max-w-[60ch] text-[15px] text-mute">
                        These are the defaults every search follows. A search can set its own
                        autonomy, target, sequence, answers, hand-offs and credits on its plan.
                        Parley reads them before every action, and a change applies from the next
                        one.
                    </p>

                    <PauseEverything />

                    <Section
                        title="Autonomy"
                        sub="Every search uses this unless its plan says otherwise"
                    >
                        <AutonomyPicker
                            label="Autonomy"
                            value={form.autonomy}
                            onChange={(autonomy) => {
                                update((r) => ({ ...r, autonomy }));
                            }}
                        />
                        <p className="m-0 mt-2.5 text-[12.5px] text-mute">
                            At every level the daily limit, quiet hours and never-contact list
                            apply, interest and anything Parley isn't sure about comes to you, and
                            every send has a short grace period you can cancel.
                        </p>
                    </Section>

                    <Section
                        title="Outreach"
                        sub="Parley sources more when a search drops below its target"
                    >
                        <Card className="mt-0">
                            <Sentence error={errors.target}>
                                <label htmlFor={ids.target}>Keep about</label>
                                <input
                                    id={ids.target}
                                    inputMode="numeric"
                                    value={targetText}
                                    aria-invalid={errors.target ? true : undefined}
                                    onChange={(e) => {
                                        const text = e.target.value
                                            .replace(/[^\d]/g, "")
                                            .slice(0, 3);
                                        setTargetText(text);
                                        update((r) => ({
                                            ...r,
                                            target: text === "" ? 0 : Number(text),
                                        }));
                                    }}
                                    className={cx(inlineInput, "w-[3.4ch]")}
                                />
                                <span>people in outreach per search.</span>
                            </Sentence>
                            <div className="border-t border-line px-4 py-3.5">
                                <div className="mb-2.5 text-[13px] font-medium">Sequence</div>
                                <SequenceFields
                                    steps={form.sequence}
                                    onChange={(sequence) => {
                                        update((r) => ({ ...r, sequence }));
                                    }}
                                />
                                {errors.sequence ? (
                                    <p className="m-0 mt-1.5 text-[12.5px] text-bad">
                                        {errors.sequence}
                                    </p>
                                ) : null}
                            </div>
                        </Card>
                    </Section>

                    <Section
                        title="Replies Parley answers alone"
                        sub="Under Approve intros and Autopilot"
                    >
                        <Card className="mt-0">
                            <div className="px-4 py-3.5">
                                <AnswersPicker
                                    value={form.answers}
                                    onChange={(answers) => {
                                        update((r) => ({ ...r, answers }));
                                    }}
                                />
                            </div>
                            <Sentence>
                                <span className="font-ui text-[13.5px] text-mute">
                                    Interest is always handed to you, and so is any answer Parley
                                    isn't confident about.
                                </span>
                            </Sentence>
                        </Card>
                    </Section>

                    <Section title="Hand the conversation to me when the candidate">
                        <Card className="mt-0">
                            {form.handoff.length === 0 ? (
                                <Sentence>
                                    <span className="font-ui text-[13.5px] text-mute">
                                        No hand-off rules of your own yet. Add one below.
                                    </span>
                                </Sentence>
                            ) : null}
                            {form.handoff.map((rule, i) => (
                                <Sentence key={ruleKeys.keys[i] ?? `new-${String(i)}`}>
                                    <input
                                        aria-label={`Hand-off rule ${String(i + 1)}`}
                                        value={rule}
                                        onChange={(e) => {
                                            update((r) => ({
                                                ...r,
                                                handoff: r.handoff.map((h, k) =>
                                                    k === i ? e.target.value : h,
                                                ),
                                            }));
                                        }}
                                        className="min-w-0 flex-1 border-0 bg-transparent font-prose text-[16.5px] text-ink outline-none"
                                    />
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        onClick={() => {
                                            removeRule(i);
                                        }}
                                    >
                                        Remove
                                    </Button>
                                </Sentence>
                            ))}
                            <Sentence>
                                <span className="text-mute">
                                    Always: says they're interested, or asks anything only you can
                                    answer or promise.
                                </span>
                                <span className="ml-auto">
                                    <Pill>
                                        <Icon name="lock" size={11} /> Built in
                                    </Pill>
                                </span>
                            </Sentence>
                            <form
                                className="flex items-center gap-2 border-t border-line px-4 py-2.5"
                                onSubmit={(e) => {
                                    e.preventDefault();
                                    addRule();
                                }}
                            >
                                <label htmlFor={ids.add} className="sr-only">
                                    New hand-off rule
                                </label>
                                <input
                                    id={ids.add}
                                    value={newRule}
                                    onChange={(e) => {
                                        setNewRule(e.target.value);
                                    }}
                                    placeholder="asks about visa sponsorship"
                                    className="min-w-0 flex-1 border-0 bg-transparent text-[14px] text-ink outline-none placeholder:text-faint"
                                />
                                <Button type="submit" size="sm" disabled={newRule.trim() === ""}>
                                    <Icon name="plus" size={14} /> Add
                                </Button>
                            </form>
                        </Card>
                        {errors.handoff ? (
                            <p className="m-0 mt-1.5 text-[12.5px] text-bad">{errors.handoff}</p>
                        ) : null}
                    </Section>

                    <Section title="Limits" sub="Checked before every send, in every search">
                        <Card className="mt-0">
                            <Sentence error={errors.daily_limit}>
                                <label htmlFor={ids.limit}>Send at most</label>
                                <input
                                    id={ids.limit}
                                    inputMode="numeric"
                                    value={rules.limitText}
                                    aria-invalid={errors.daily_limit ? true : undefined}
                                    onChange={(e) => {
                                        const text = e.target.value
                                            .replace(/[^\d]/g, "")
                                            .slice(0, 3);
                                        rules.setLimitText(text);
                                        update((r) => ({
                                            ...r,
                                            daily_limit: text === "" ? 0 : Number(text),
                                        }));
                                    }}
                                    className={cx(inlineInput, "w-[3.4ch]")}
                                />
                                <span>emails a day.</span>
                                <SendsToday state={usage.state} />
                            </Sentence>
                            <Sentence error={errors.quiet_from ?? errors.quiet_to ?? errors.tz}>
                                <label htmlFor={ids.from}>Don't send between</label>
                                <input
                                    id={ids.from}
                                    inputMode="numeric"
                                    placeholder="00:00"
                                    maxLength={5}
                                    value={form.quiet_hours.from}
                                    aria-invalid={errors.quiet_from ? true : undefined}
                                    onChange={(e) => {
                                        update((r) => ({
                                            ...r,
                                            quiet_hours: { ...r.quiet_hours, from: e.target.value },
                                        }));
                                    }}
                                    className={cx(inlineInput, "w-[5.4ch]")}
                                />
                                <label htmlFor={ids.to}>and</label>
                                <input
                                    id={ids.to}
                                    inputMode="numeric"
                                    placeholder="00:00"
                                    maxLength={5}
                                    value={form.quiet_hours.to}
                                    aria-invalid={errors.quiet_to ? true : undefined}
                                    onChange={(e) => {
                                        update((r) => ({
                                            ...r,
                                            quiet_hours: { ...r.quiet_hours, to: e.target.value },
                                        }));
                                    }}
                                    className={cx(inlineInput, "w-[5.4ch]")}
                                />
                                <label htmlFor={ids.tz} className="sr-only">
                                    Time zone
                                </label>
                                <select
                                    id={ids.tz}
                                    value={form.quiet_hours.tz}
                                    aria-invalid={errors.tz ? true : undefined}
                                    onChange={(e) => {
                                        update((r) => ({
                                            ...r,
                                            quiet_hours: { ...r.quiet_hours, tz: e.target.value },
                                        }));
                                    }}
                                    className={cx(inlineInput, "text-left text-[15px]")}
                                >
                                    {TIME_ZONES.map((z) => (
                                        <option key={z.id} value={z.id}>
                                            {z.label}
                                        </option>
                                    ))}
                                </select>
                                <span>time.</span>
                                {quietSpan ? (
                                    <span className="ml-auto font-mono text-xs text-faint">
                                        {quietSpan}h quiet
                                    </span>
                                ) : null}
                            </Sentence>
                        </Card>
                        <UsageNote
                            state={usage.state}
                            onRetry={() => {
                                usage.reload(false).catch(() => undefined);
                            }}
                        />
                        <p className="m-0 mt-1.5 text-[12.5px] text-mute">
                            {quietSpan === 0
                                ? "The same start and end mean no quiet hours, so emails send at any time of day."
                                : "A message that comes due during quiet hours waits until they end."}
                        </p>
                    </Section>

                    <Section
                        title="Leave out"
                        sub="Companies and email domains Parley never sources or contacts"
                    >
                        <Card className="mt-0">
                            <div className="grid grid-cols-2 gap-3 px-4 py-3.5 max-sm:grid-cols-1">
                                <div className="flex flex-col gap-1">
                                    <label
                                        htmlFor={ids.companies}
                                        className="text-xs font-medium text-mute"
                                    >
                                        Companies
                                    </label>
                                    <textarea
                                        id={ids.companies}
                                        rows={3}
                                        placeholder="One per line"
                                        className={cx(
                                            inputClass,
                                            "resize-y py-[7px] text-[13.5px]",
                                        )}
                                        value={form.exclude.companies.join("\n")}
                                        onChange={(e) => {
                                            update((r) => ({
                                                ...r,
                                                exclude: {
                                                    ...r.exclude,
                                                    companies: lines(e.target.value),
                                                },
                                            }));
                                        }}
                                    />
                                </div>
                                <div className="flex flex-col gap-1">
                                    <label
                                        htmlFor={ids.domains}
                                        className="text-xs font-medium text-mute"
                                    >
                                        Email domains
                                    </label>
                                    <textarea
                                        id={ids.domains}
                                        rows={3}
                                        placeholder="acme.com"
                                        aria-invalid={errors.exclude ? true : undefined}
                                        className={cx(
                                            inputClass,
                                            "resize-y py-[7px] text-[13.5px]",
                                        )}
                                        value={form.exclude.domains.join("\n")}
                                        onChange={(e) => {
                                            update((r) => ({
                                                ...r,
                                                exclude: {
                                                    ...r.exclude,
                                                    domains: lines(e.target.value),
                                                },
                                            }));
                                        }}
                                    />
                                </div>
                            </div>
                        </Card>
                        {errors.exclude ? (
                            <p className="m-0 mt-1.5 text-[12.5px] text-bad">{errors.exclude}</p>
                        ) : null}
                    </Section>

                    <div className="mt-8 flex items-center justify-end gap-3 max-md:flex-wrap">
                        {rules.result ? (
                            <FormNote tone={rules.result.tone}>{rules.result.text}</FormNote>
                        ) : null}
                        {rules.dirty ? (
                            <span className="text-[12.5px] text-faint">
                                You have unsaved changes.
                            </span>
                        ) : null}
                        {saveButton}
                    </div>

                    <Section
                        title="Never contact"
                        sub="Checked before every email and LinkedIn note"
                    >
                        <NeverContactList />
                    </Section>

                    <Section title="Sending from" sub="Emails go out from your own Gmail">
                        <GmailConnection returnTo="/rules" />
                    </Section>

                    <RecentDecisions />
                </div>
            </div>
        </>
    );
}

/** Pause everything: no sends and no new work in any search until it's resumed. Saved at once. */
function PauseEverything() {
    const me = useMe();
    const { setPaused } = useSession();
    const paused = me.user.paused_at !== null;
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function toggle() {
        setBusy(true);
        setError(null);
        try {
            setPaused(paused ? await resumeEverything() : await pauseEverything());
            reloadSearches().catch(() => undefined);
        } catch (e) {
            setError(
                describeError(
                    e,
                    paused
                        ? "Parley couldn't resume. Try again."
                        : "Parley couldn't pause. Try again.",
                ),
            );
        } finally {
            setBusy(false);
        }
    }

    return (
        <Section title="Pause everything">
            <Card className="mt-0" need={paused} label="Pause everything">
                <div className="flex flex-wrap items-center gap-3 px-4 py-3">
                    <Icon name={paused ? "pause" : "play"} size={15} />
                    <p className="m-0 min-w-0 flex-1 text-[13.5px]" data-testid="pause-state">
                        {paused
                            ? "Everything is paused. Nothing sends and no new work starts until you resume, and each search picks up where it stopped."
                            : "Parley is working within these rules. Pausing stops every send and all new work at once."}
                    </p>
                    <Button
                        size="sm"
                        variant={paused ? "primary" : "default"}
                        busy={busy}
                        onClick={() => {
                            toggle().catch(() => undefined);
                        }}
                    >
                        {paused ? "Resume everything" : "Pause everything"}
                    </Button>
                </div>
                {error ? (
                    <p
                        role="alert"
                        className="m-0 border-t border-line px-4 py-2 text-[12.5px] text-bad"
                    >
                        {error}
                    </p>
                ) : null}
            </Card>
        </Section>
    );
}

type UsageState =
    | { status: "loading" }
    | { status: "failed"; error: unknown }
    | { status: "ready"; usage: Usage };

/** GET /api/settings/usage: today's sends and whether it's quiet hours now. Read on mount and
    after each save; `quiet` keeps the numbers shown while it reads again. */
function useUsage() {
    const [state, setState] = useState<UsageState>({ status: "loading" });
    const read = useCallback((quiet: boolean, signal?: AbortSignal) => {
        return getUsage(signal).then(
            (usage) => {
                setState({ status: "ready", usage });
            },
            (error: unknown) => {
                if (signal?.aborted) return;
                setState((current) =>
                    quiet && current.status === "ready" ? current : { status: "failed", error },
                );
            },
        );
    }, []);
    const reload = useCallback(
        (quiet: boolean) => {
            if (!quiet) setState({ status: "loading" });
            return read(quiet);
        },
        [read],
    );
    useEffect(() => {
        const controller = new AbortController();
        read(false, controller.signal).catch(() => undefined);
        return () => {
            controller.abort();
        };
    }, [read]);
    return { state, reload };
}

/** "3 of 40 sent today", with a bar, beside the daily limit. */
function SendsToday({ state }: { state: UsageState }) {
    if (state.status === "loading") {
        return (
            <span
                aria-label="Loading today's sends"
                className="ml-auto h-2.5 w-[120px] flex-none animate-pulse rounded-[5px] bg-soft2"
            />
        );
    }
    if (state.status === "failed") return null;
    const { sends_today: sent, daily_limit: limit } = state.usage;
    const full = sent >= limit;
    return (
        <span
            className="ml-auto flex flex-none items-center gap-2 font-ui text-[12.5px] text-mute"
            data-testid="sends-today"
        >
            <span className={cx("font-mono", full && "text-bad")}>
                {sent} of {limit} sent today
            </span>
            <span aria-hidden="true" className="h-1 w-[56px] overflow-hidden rounded-sm bg-soft2">
                <i
                    className={cx("block h-full", full ? "bg-bad" : "bg-acc")}
                    style={{
                        width: `${String(limit > 0 ? Math.min(100, (sent / limit) * 100) : 0)}%`,
                    }}
                />
            </span>
        </span>
    );
}

/** Whether quiet hours are on now and when they end, or why that couldn't be read. */
function UsageNote({ state, onRetry }: { state: UsageState; onRetry: () => void }) {
    if (state.status === "loading") return null;
    if (state.status === "failed") {
        return (
            <div className="mt-2.5 flex items-center gap-3">
                <p role="alert" className="m-0 flex-1 text-[12.5px] text-mute">
                    {describeError(state.error, "Today's sends couldn't be loaded.")}
                </p>
                <Button size="sm" variant="ghost" onClick={onRetry}>
                    Try again
                </Button>
            </div>
        );
    }
    const { quiet_until: until, tz, sends_today: sent, daily_limit: limit } = state.usage;
    const parts: string[] = [];
    if (until) {
        const end = new Date(until).toLocaleTimeString("en-US", {
            hour: "numeric",
            minute: "2-digit",
            timeZone: tz,
        });
        parts.push(`It's quiet hours now, so approved emails wait until ${end}.`);
    } else {
        parts.push("It isn't quiet hours now.");
    }
    if (sent >= limit) parts.push("Today's limit is reached, so more emails go out tomorrow.");
    return (
        <p className="m-0 mt-2.5 text-[12.5px] text-mute" data-testid="quiet-now">
            {parts.join(" ")}
        </p>
    );
}

type DecisionsState =
    | { status: "loading" }
    | { status: "failed"; error: unknown }
    | {
          status: "ready";
          decisions: Decision[];
          before: string | null;
          more: "idle" | "loading" | "failed";
      };

function RecentDecisions() {
    const [state, setState] = useState<DecisionsState>({ status: "loading" });

    const fetchFirst = useCallback((controller: AbortController) => {
        getDecisions(null, DECISIONS_SHOWN, controller.signal).then(
            (page) => {
                setState({
                    status: "ready",
                    decisions: page.decisions,
                    before: page.before,
                    more: "idle",
                });
            },
            (error: unknown) => {
                if (!controller.signal.aborted) setState({ status: "failed", error });
            },
        );
    }, []);

    useEffect(() => {
        const controller = new AbortController();
        fetchFirst(controller);
        return () => {
            controller.abort();
        };
    }, [fetchFirst]);

    function retry() {
        setState({ status: "loading" });
        fetchFirst(new AbortController());
    }

    const older = state.status === "ready" ? state.before : null;

    async function showOlder(before: string) {
        const update = (
            next: (s: Extract<DecisionsState, { status: "ready" }>) => DecisionsState,
        ) => {
            setState((s) => (s.status === "ready" ? next(s) : s));
        };
        update((s) => ({ ...s, more: "loading" }));
        try {
            const page = await getDecisions(before, DECISIONS_SHOWN);
            update((s) => ({
                ...s,
                decisions: [...s.decisions, ...page.decisions],
                before: page.before,
                more: "idle",
            }));
        } catch {
            update((s) => ({ ...s, more: "failed" }));
        }
    }

    return (
        <Section title="Recent decisions" sub="What you answered, newest first">
            <Card
                className="mt-0"
                label="Recent decisions"
                aria-busy={state.status === "loading" || undefined}
            >
                {state.status === "loading" ? (
                    <div className="px-4 py-3.5" aria-label="Loading the decisions">
                        <div className="h-2.5 w-[58%] animate-pulse rounded-[5px] bg-soft2" />
                        <div className="mt-3 h-2.5 w-[76%] animate-pulse rounded-[5px] bg-soft2" />
                        <div className="mt-3 h-2.5 w-[44%] animate-pulse rounded-[5px] bg-soft2" />
                    </div>
                ) : state.status === "failed" ? (
                    <div className="flex items-center gap-3 px-4 py-3">
                        <p role="alert" className="m-0 flex-1 text-[13.5px] text-mute">
                            {describeError(state.error, "The recent decisions couldn't be loaded.")}
                        </p>
                        <Button size="sm" onClick={retry}>
                            Try again
                        </Button>
                    </div>
                ) : state.decisions.length === 0 ? (
                    <EmptyRow icon="clock">
                        No decisions yet. What you approve, skip, send or dismiss is listed here.
                    </EmptyRow>
                ) : (
                    <ol aria-label="Decisions" className="m-0 list-none p-0">
                        {state.decisions.map((d) => (
                            <li
                                key={d.id}
                                className="grid grid-cols-[104px_minmax(0,1fr)] gap-3 border-t border-line px-4 py-2.5 text-[13.5px] first:border-t-0 max-md:grid-cols-1 max-md:gap-0.5"
                            >
                                <time
                                    dateTime={d.at}
                                    className="pt-px font-mono text-xs text-faint"
                                >
                                    {whenLabel(d.at)}
                                </time>
                                <div className="min-w-0">
                                    {d.what}
                                    {d.search ? (
                                        <small className="mt-0.5 block text-[12.5px] text-mute">
                                            {d.search}
                                        </small>
                                    ) : null}
                                </div>
                            </li>
                        ))}
                    </ol>
                )}
                {state.status === "ready" && older !== null ? (
                    <div className="flex items-center justify-end gap-2 border-t border-line px-4 py-2">
                        {state.more === "failed" ? (
                            <span role="alert" className="mr-auto text-[12.5px] text-bad">
                                Older decisions couldn't be loaded.
                            </span>
                        ) : null}
                        <Button
                            variant="ghost"
                            size="sm"
                            busy={state.more === "loading"}
                            onClick={() => {
                                showOlder(older).catch(() => undefined);
                            }}
                        >
                            Show older
                        </Button>
                    </div>
                ) : null}
            </Card>
            <p className="m-0 mt-3.5 text-[13px] text-mute">
                Scores use job-related evidence from the rubric only, and each keeps its reasons.
                Fit is a priority for outreach; you decide who is contacted.
            </p>
        </Section>
    );
}

/** "Nov 26, 9:42 AM", or the time alone for today. */
function whenLabel(iso: string, now = new Date()): string {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const time = date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    const today = date.toDateString() === now.toDateString();
    return today
        ? time
        : `${date.toLocaleDateString("en-US", { month: "short", day: "numeric" })}, ${time}`;
}
