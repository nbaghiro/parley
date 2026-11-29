/* Ground rules (plan 13 M6, d2's control screen): what the recruiter approves, the daily limit
   and quiet hours, when a conversation is handed to them, who Parley never contacts, the Gmail
   it sends from, and the recent decisions from the log. The rules save together through
   PUT /api/settings; the never-contact list and Gmail save as soon as they change. */

import { useCallback, useEffect, useId, useState } from "react";

import { getUsage, type Usage } from "@/lib/api/endpoints";
import { describeError } from "@/lib/api/http";
import { getDecisions, type Decision } from "@/lib/decisions";
import { TIME_ZONES, quietHoursLength, type Approval } from "@/lib/rules";
import { useRulesForm } from "@/lib/useRulesForm";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { FormNote } from "@/ui/Field";
import { Icon } from "@/ui/Icon";
import { Pill } from "@/ui/Pill";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";

import { BlockList } from "./BlockList";
import { GmailConnection } from "./GmailConnection";
import { Section, Sentence, inlineInput } from "./RulesParts";

const APPROVAL: { id: Approval; label: string; desc: string }[] = [
  {
    id: "every_message",
    label: "Every message",
    desc: "You approve each message before it sends, follow-ups included.",
  },
  {
    id: "intro_only",
    label: "Intros only",
    desc: "You approve the first message to each person. Their follow-ups send on schedule.",
  },
];

/** How many decisions show at first, and how many more each Show older adds. */
export const DECISIONS_SHOWN = 8;

export function GroundRules() {
  const rules = useRulesForm(["daily_limit", "quiet_from", "quiet_to", "tz", "handoff"]);
  const { form, errors, update } = rules;
  const usage = useUsage();
  const [newRule, setNewRule] = useState("");
  const ids = { limit: useId(), from: useId(), to: useId(), tz: useId(), add: useId() };

  function addRule() {
    const text = newRule.trim();
    if (!text) return;
    update((r) => ({ ...r, handoff: [...r.handoff, text] }));
    setNewRule("");
  }

  const saveButton = (
    <Button
      variant="primary"
      size="sm"
      onClick={() => void rules.save().then((saved) => (saved ? usage.reload(true) : undefined))}
      busy={rules.saving}
      disabled={!rules.dirty}
    >
      {rules.saving ? "Saving" : "Save changes"}
    </Button>
  );
  const quietSpan =
    errors.quiet_from || errors.quiet_to ? null : quietHoursLength(form.quiet_hours.from, form.quiet_hours.to);

  return (
    <>
      <TopBar parts={["Ground rules"]} actions={saveButton} />
      <div className="flex-1 overflow-auto">
        <div className="mx-auto max-w-[720px] px-6 pt-5 pb-28 max-md:px-4">
          <h1 className="mt-3 mb-2 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">Ground rules</h1>
          <p className="m-0 mb-2 max-w-[60ch] text-[15px] text-mute">
            These apply to every search you run. Parley reads them before every action, and a change applies from the next one.
          </p>

          {rules.result ? (
            <div className="mt-4">
              <FormNote tone={rules.result.tone}>{rules.result.text}</FormNote>
            </div>
          ) : null}

          <Section title="What you approve">
            <div role="radiogroup" aria-label="What you approve" className="grid grid-cols-2 gap-2.5 max-md:grid-cols-1">
              {APPROVAL.map((option) => {
                const on = form.approval === option.id;
                return (
                  <button
                    key={option.id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    onClick={() => update((r) => ({ ...r, approval: option.id }))}
                    className={cx(
                      "cursor-pointer rounded-xl border bg-card p-3.5 text-left text-[12.5px] leading-[1.45] text-mute",
                      on ? "border-pri shadow-[0_0_0_1px_var(--pri)]" : "border-line hover:border-line2",
                    )}
                  >
                    <b className="mb-1.5 flex items-center gap-2 text-[13.5px] font-semibold text-ink">
                      <span
                        aria-hidden="true"
                        className={cx("size-3.5 flex-none rounded-full border-line2", on ? "border-4 border-pri" : "border-[1.5px]")}
                      />
                      {option.label}
                    </b>
                    {option.desc}
                  </button>
                );
              })}
            </div>
          </Section>

          <Section title="Limits" sub="Checked before every send">
            <Card className="mt-0">
              <Sentence error={errors.daily_limit}>
                <label htmlFor={ids.limit}>Send at most</label>
                <input
                  id={ids.limit}
                  inputMode="numeric"
                  value={rules.limitText}
                  aria-invalid={errors.daily_limit ? true : undefined}
                  onChange={(e) => {
                    const text = e.target.value.replace(/[^\d]/g, "").slice(0, 3);
                    rules.setLimitText(text);
                    update((r) => ({ ...r, daily_limit: text === "" ? 0 : Number(text) }));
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
                  onChange={(e) => update((r) => ({ ...r, quiet_hours: { ...r.quiet_hours, from: e.target.value } }))}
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
                  onChange={(e) => update((r) => ({ ...r, quiet_hours: { ...r.quiet_hours, to: e.target.value } }))}
                  className={cx(inlineInput, "w-[5.4ch]")}
                />
                <label htmlFor={ids.tz} className="sr-only">
                  Time zone
                </label>
                <select
                  id={ids.tz}
                  value={form.quiet_hours.tz}
                  aria-invalid={errors.tz ? true : undefined}
                  onChange={(e) => update((r) => ({ ...r, quiet_hours: { ...r.quiet_hours, tz: e.target.value } }))}
                  className={cx(inlineInput, "text-left text-[15px]")}
                >
                  {TIME_ZONES.map((z) => (
                    <option key={z.id} value={z.id}>
                      {z.label}
                    </option>
                  ))}
                </select>
                <span>time.</span>
                {quietSpan ? <span className="ml-auto font-mono text-xs text-faint">{quietSpan}h quiet</span> : null}
              </Sentence>
            </Card>
            <UsageNote state={usage.state} onRetry={() => usage.reload(false)} />
            <p className="m-0 mt-1.5 text-[12.5px] text-mute">
              {quietSpan === 0
                ? "The same start and end mean no quiet hours, so emails send at any time of day."
                : "A message that comes due during quiet hours waits until they end."}
            </p>
          </Section>

          <Section title="Hand the conversation to me when the candidate">
            <Card className="mt-0">
              {form.handoff.length === 0 ? (
                <Sentence>
                  <span className="font-ui text-[13.5px] text-mute">No hand-off rules of your own yet. Add one below.</span>
                </Sentence>
              ) : null}
              {form.handoff.map((rule, i) => (
                <Sentence key={i}>
                  <input
                    aria-label={`Hand-off rule ${i + 1}`}
                    value={rule}
                    onChange={(e) => update((r) => ({ ...r, handoff: r.handoff.map((h, k) => (k === i ? e.target.value : h)) }))}
                    className="min-w-0 flex-1 border-0 bg-transparent font-prose text-[16.5px] text-ink outline-none"
                  />
                  <Button variant="ghost" size="sm" onClick={() => update((r) => ({ ...r, handoff: r.handoff.filter((_, k) => k !== i) }))}>
                    Remove
                  </Button>
                </Sentence>
              ))}
              <Sentence>
                <span className="text-mute">Always: anything only you can answer or promise.</span>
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
                  onChange={(e) => setNewRule(e.target.value)}
                  placeholder="asks about visa sponsorship"
                  className="min-w-0 flex-1 border-0 bg-transparent text-[14px] text-ink outline-none placeholder:text-faint"
                />
                <Button type="submit" size="sm" disabled={newRule.trim() === ""}>
                  <Icon name="plus" size={14} /> Add
                </Button>
              </form>
            </Card>
            {errors.handoff ? <p className="m-0 mt-1.5 text-[12.5px] text-bad">{errors.handoff}</p> : null}
          </Section>

          <div className="mt-8 flex items-center justify-end gap-3">
            {rules.dirty ? <span className="text-[12.5px] text-faint">You have unsaved changes.</span> : null}
            {saveButton}
          </div>

          <Section title="Never contact" sub="Checked before every email and LinkedIn note">
            <BlockList />
          </Section>

          <Section title="Sending from" sub="Approved emails go out from your own Gmail">
            <GmailConnection returnTo="/rules" />
          </Section>

          <RecentDecisions />
        </div>
      </div>
    </>
  );
}

type UsageState = { status: "loading" } | { status: "failed"; error: unknown } | { status: "ready"; usage: Usage };

/** GET /api/settings/usage: today's sends and whether it's quiet hours now. Read on mount and
    after each save; `quiet` keeps the numbers shown while it reads again. */
function useUsage() {
  const [state, setState] = useState<UsageState>({ status: "loading" });
  const read = useCallback((quiet: boolean, signal?: AbortSignal) => {
    return getUsage(signal).then(
      (usage) => setState({ status: "ready", usage }),
      (error: unknown) => {
        if (signal?.aborted) return;
        setState((current) => (quiet && current.status === "ready" ? current : { status: "failed", error }));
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
    void read(false, controller.signal);
    return () => controller.abort();
  }, [read]);
  return { state, reload };
}

/** "3 of 40 sent today", with a bar, beside the daily limit. */
function SendsToday({ state }: { state: UsageState }) {
  if (state.status === "loading") {
    return <span aria-label="Loading today's sends" className="ml-auto h-2.5 w-[120px] flex-none animate-pulse rounded-[5px] bg-soft2" />;
  }
  if (state.status === "failed") return null;
  const { sends_today: sent, daily_limit: limit } = state.usage;
  const full = sent >= limit;
  return (
    <span className="ml-auto flex flex-none items-center gap-2 font-ui text-[12.5px] text-mute" data-testid="sends-today">
      <span className={cx("font-mono", full && "text-bad")}>
        {sent} of {limit} sent today
      </span>
      <span aria-hidden="true" className="h-1 w-[56px] overflow-hidden rounded-sm bg-soft2">
        <i className={cx("block h-full", full ? "bg-bad" : "bg-acc")} style={{ width: `${limit > 0 ? Math.min(100, (sent / limit) * 100) : 0}%` }} />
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
    const end = new Date(until).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz });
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
  | { status: "ready"; decisions: Decision[]; before: string | null; more: "idle" | "loading" | "failed" };

function RecentDecisions() {
  const [state, setState] = useState<DecisionsState>({ status: "loading" });

  const fetchFirst = useCallback((controller: AbortController) => {
    getDecisions(null, DECISIONS_SHOWN, controller.signal).then(
      (page) => setState({ status: "ready", decisions: page.decisions, before: page.before, more: "idle" }),
      (error: unknown) => {
        if (!controller.signal.aborted) setState({ status: "failed", error });
      },
    );
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchFirst(controller);
    return () => controller.abort();
  }, [fetchFirst]);

  function retry() {
    setState({ status: "loading" });
    fetchFirst(new AbortController());
  }

  const visible = state.status === "ready" ? state.decisions : [];
  const canShowMore = state.status === "ready" && state.before !== null;

  async function showOlder() {
    if (state.status !== "ready" || !state.before) return;
    setState({ ...state, more: "loading" });
    try {
      const page = await getDecisions(state.before, DECISIONS_SHOWN);
      setState({ status: "ready", decisions: [...state.decisions, ...page.decisions], before: page.before, more: "idle" });
    } catch {
      setState({ ...state, more: "failed" });
    }
  }

  return (
    <Section title="Recent decisions" sub="Every approval, send and change, with who made it and why">
      <Card className="mt-0" label="Recent decisions" aria-busy={state.status === "loading" || undefined}>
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
        ) : visible.length === 0 ? (
          <p className="m-0 px-4 py-3 text-[13.5px] text-mute">
            No decisions yet. Approvals, sends and changes to your rules will be listed here.
          </p>
        ) : (
          <ol aria-label="Decisions" className="m-0 list-none p-0">
            {visible.map((d) => (
              <li key={d.id} className="grid grid-cols-[104px_minmax(0,1fr)] gap-3 border-t border-line px-4 py-2.5 text-[13.5px] first:border-t-0 max-md:grid-cols-1 max-md:gap-0.5">
                <time dateTime={d.at} className="pt-px font-mono text-xs text-faint">
                  {whenLabel(d.at)}
                </time>
                <div className="min-w-0">
                  <b className="font-medium">{d.who}</b>: {d.what}
                  {d.why ? <small className="mt-0.5 block text-[12.5px] text-mute">{d.why}</small> : null}
                </div>
              </li>
            ))}
          </ol>
        )}
        {canShowMore ? (
          <div className="flex items-center justify-end gap-2 border-t border-line px-4 py-2">
            {state.status === "ready" && state.more === "failed" ? (
              <span role="alert" className="mr-auto text-[12.5px] text-bad">
                Older decisions couldn't be loaded.
              </span>
            ) : null}
            <Button variant="ghost" size="sm" busy={state.status === "ready" && state.more === "loading"} onClick={() => void showOlder()}>
              Show older
            </Button>
          </div>
        ) : null}
      </Card>
      <p className="m-0 mt-3.5 text-[13px] text-mute">
        Scores use job-related evidence from the rubric only, and each keeps its reasons. Fit is a priority for outreach; you
        decide who is contacted.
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
  return today ? time : `${date.toLocaleDateString("en-US", { month: "short", day: "numeric" })}, ${time}`;
}
