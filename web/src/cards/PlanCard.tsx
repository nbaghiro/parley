/* The plan card (d2's memo): the brief section by section, then how Parley runs the search
   (autonomy, how many people in outreach, the sequence, which replies it answers alone, when it
   hands over and how many provider credits it may spend). Each part shows who set it and has an
   Edit button; Start search sits at the foot while the search is a draft. A brief edit runs
   `edit_section`, a rule edit `set_rules` (null puts the recruiter's default back), and Start
   runs `start`. Each comes back with the refreshed card. */

import { useId, useState, type KeyboardEvent, type ReactNode } from "react";

import type { CardOf } from "@/lib/api/conversation";
import { describeError, errorCode } from "@/lib/api/http";
import { AUTONOMY_LABELS, ANSWER_INTENTS, numberOr, sequenceSummary } from "@/lib/rules";
import { Button, IconButton } from "@/ui/Button";
import { Card, CardFooter } from "@/ui/Card";
import { inputClass } from "@/ui/Field";
import { Icon } from "@/ui/Icon";
import { Pill } from "@/ui/Pill";
import { cx } from "@/ui/cx";

import {
    RULE_KEYS,
    SECTIONS,
    SECTION_TITLES,
    STATUS_LABELS,
    CREDITS_MAX,
    cleanSection,
    draftOf,
    linesToList,
    overrides,
    partOwner,
    planSubtitle,
    rubricTotal,
    sectionProblem,
    seenArgs,
    rubricShares,
    weightWidth,
    type Criteria,
    type PartDraft,
    type PlanPart,
    type Role,
} from "./plan";
import { AnswersPicker, AutonomyPicker, SequenceFields, SequenceView } from "./RuleFields";
import type { CardProps } from "./types";

type Plan = CardOf<"plan">;

const FOOTER_NOTES: Record<Plan["status"], string> = {
    draft: "Nothing runs until you start it.",
    running: "Running. Change any part and Parley uses it from the next step.",
    paused: "Paused. Nothing sends until you resume it.",
    closed: "This search is closed.",
};

function footerNote(plan: Plan): string {
    if (plan.status === "draft" && plan.missing.length)
        return `Before starting: ${plan.missing.join(" ")}`;
    return FOOTER_NOTES[plan.status];
}

export function PlanCard({ card: plan, act }: CardProps<Plan>) {
    const title = plan.title || "New search";
    const [editing, setEditing] = useState<PlanPart | null>(null);
    const [starting, setStarting] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const canEdit = plan.status !== "closed";
    // The card's start action resumes a paused search, as Resume in the header menu does.
    const paused = plan.status === "paused";

    async function start() {
        setError(null);
        setStarting(true);
        try {
            await act("start");
        } catch (e) {
            setError(
                describeError(
                    e,
                    paused
                        ? "The search couldn't be resumed. Try again."
                        : "The search couldn't be started. Try again.",
                ),
            );
        } finally {
            setStarting(false);
        }
    }

    return (
        <Card label={`Plan: ${title}`} data-card="plan">
            <header className="px-5 pt-4 pb-3">
                <h3 className="m-0 font-prose text-[22px] leading-[1.2] font-medium tracking-[-0.01em]">
                    {title}
                </h3>
                <p className="mt-1 mb-0 text-[13px] text-mute">{planSubtitle(plan)}</p>
            </header>
            {SECTIONS.map((key) => (
                <PlanSection
                    key={key}
                    sectionKey={key}
                    plan={plan}
                    editing={editing === key}
                    canEdit={canEdit && (editing === null || editing === key)}
                    onEdit={() => {
                        setEditing(key);
                    }}
                    onDone={() => {
                        setEditing(null);
                    }}
                    save={(value, seen) => act("edit_section", { section: key, value, ...seen })}
                />
            ))}
            <h4 className="m-0 border-t border-line bg-soft px-5 py-2 text-xs font-medium text-mute">
                How Parley runs this search
            </h4>
            {RULE_KEYS.map((key) => (
                <PlanSection
                    key={key}
                    sectionKey={key}
                    plan={plan}
                    editing={editing === key}
                    canEdit={canEdit && (editing === null || editing === key)}
                    onEdit={() => {
                        setEditing(key);
                    }}
                    onDone={() => {
                        setEditing(null);
                    }}
                    save={(value, seen) => act("set_rules", { [key]: value, ...seen })}
                    onReset={
                        overrides(plan, key) && canEdit && editing === null
                            ? () => act("set_rules", { [key]: null })
                            : undefined
                    }
                />
            ))}
            {error ? (
                <p
                    role="alert"
                    className="m-0 border-t border-line px-5 py-2.5 text-[13px] text-bad"
                >
                    {error}
                </p>
            ) : null}
            <CardFooter note={footerNote(plan)}>
                {plan.status === "draft" || plan.status === "paused" ? (
                    <Button
                        variant="primary"
                        size="sm"
                        busy={starting}
                        onClick={() => {
                            start().catch(() => undefined);
                        }}
                        disabled={editing !== null || (!paused && !plan.can_start)}
                    >
                        <Icon name="play" size={13} />
                        {paused
                            ? starting
                                ? "Resuming"
                                : "Resume"
                            : starting
                              ? "Starting"
                              : "Start search"}
                    </Button>
                ) : (
                    <Pill tone={plan.status === "running" ? "good" : "neutral"}>
                        {STATUS_LABELS[plan.status]}
                    </Pill>
                )}
            </CardFooter>
        </Card>
    );
}

function PlanSection({
    sectionKey,
    plan,
    editing,
    canEdit,
    onEdit,
    onDone,
    save,
    onReset,
}: {
    sectionKey: PlanPart;
    plan: Plan;
    editing: boolean;
    canEdit: boolean;
    onEdit: () => void;
    onDone: () => void;
    save: (value: unknown, seen: Record<string, unknown>) => Promise<unknown>;
    /** Puts the recruiter's default back, for a rule this search overrides. */
    onReset?: () => Promise<unknown>;
}) {
    const title = SECTION_TITLES[sectionKey];
    const owner = partOwner(plan, sectionKey);
    const headingId = useId();
    const [resetError, setResetError] = useState<string | null>(null);

    return (
        <section
            aria-labelledby={headingId}
            className="grid grid-cols-[140px_minmax(0,1fr)] gap-4 border-t border-line px-5 py-3.5 max-sm:grid-cols-1 max-sm:gap-2"
        >
            <h4 className="m-0 flex flex-col gap-1 text-[13px] font-semibold">
                <span id={headingId}>{title}</span>
                {owner.label ? (
                    <small className="inline-flex items-center gap-1 text-xs font-normal text-faint">
                        <Icon name={owner.mine ? "user" : "sparkle"} size={11} />
                        {owner.label}
                    </small>
                ) : null}
                {onReset ? (
                    <button
                        type="button"
                        className="w-fit cursor-pointer border-0 bg-transparent p-0 text-left text-xs font-normal text-mute underline underline-offset-2 hover:text-ink"
                        onClick={() => {
                            setResetError(null);
                            onReset().catch((e: unknown) => {
                                setResetError(
                                    describeError(
                                        e,
                                        "The default couldn't be put back. Try again.",
                                    ),
                                );
                            });
                        }}
                    >
                        Use my default
                    </button>
                ) : null}
                {resetError ? (
                    <small role="alert" className="text-xs font-normal text-bad">
                        {resetError}
                    </small>
                ) : null}
            </h4>
            {editing ? (
                <SectionEditor
                    sectionKey={sectionKey}
                    plan={plan}
                    title={title}
                    onDone={onDone}
                    save={save}
                />
            ) : (
                <div className="flex min-w-0 items-start gap-2">
                    <div className="min-w-0 flex-1">
                        <SectionView sectionKey={sectionKey} plan={plan} />
                    </div>
                    {canEdit ? (
                        <IconButton
                            label={editLabel(title)}
                            onClick={onEdit}
                            className="-mt-1 size-7"
                        >
                            <Icon name="edit" size={14} />
                        </IconButton>
                    ) : null}
                </div>
            )}
        </section>
    );
}

/** "Edit how I'll score": only the first letter drops to lower case. */
function editLabel(title: string): string {
    return `Edit ${title.charAt(0).toLowerCase()}${title.slice(1)}`;
}

function Chips({
    items,
    tone = "plain",
}: {
    items: readonly string[];
    tone?: "plain" | "must" | "x";
}) {
    return (
        <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
            {items.map((item) => (
                <li
                    key={item}
                    className={cx(
                        "inline-flex items-center rounded-lg border bg-card px-[9px] py-1 text-[12.5px]",
                        tone === "must" ? "border-line2 font-medium" : "border-line",
                        tone === "x" && "text-mute line-through decoration-line2",
                    )}
                >
                    {item}
                </li>
            ))}
        </ul>
    );
}

function Empty({ children }: { children: ReactNode }) {
    return <p className="m-0 text-[13.5px] text-faint">{children}</p>;
}

const CRITERIA_LISTS: { key: keyof Criteria; label: string; tone?: "must" | "x" }[] = [
    { key: "must", label: "Must have", tone: "must" },
    { key: "nice", label: "Nice to have" },
    { key: "titles", label: "Titles" },
    { key: "companies", label: "Companies" },
    { key: "locations", label: "Locations" },
    { key: "exclude", label: "Never contact", tone: "x" },
];

const ROLE_FIELDS: { key: keyof Role; label: string }[] = [
    { key: "title", label: "Title" },
    { key: "company", label: "Company" },
    { key: "location", label: "Location" },
    { key: "level", label: "Level" },
    { key: "salary", label: "Salary" },
];

function SectionView({ sectionKey, plan }: { sectionKey: PlanPart; plan: Plan }) {
    const brief = plan.brief;
    const rules = plan.effective;
    switch (sectionKey) {
        case "role": {
            const role = brief.role.value;
            const rows = ROLE_FIELDS.filter((f) => role[f.key]);
            if (rows.length === 0) return <Empty>Not set yet.</Empty>;
            return (
                <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-[13.5px]">
                    {rows.map((f) => (
                        <div key={f.key} className="contents">
                            <dt className="text-mute">{f.label}</dt>
                            <dd className="m-0">{role[f.key]}</dd>
                        </div>
                    ))}
                </dl>
            );
        }
        case "objective":
            return brief.objective.value ? (
                <p className="m-0 font-prose text-[15.5px] leading-[1.55]">
                    {brief.objective.value}
                </p>
            ) : (
                <Empty>No objective yet.</Empty>
            );
        case "criteria": {
            const lists = CRITERIA_LISTS.filter((l) => brief.criteria.value[l.key].length > 0);
            if (lists.length === 0) return <Empty>No criteria yet.</Empty>;
            return (
                <div>
                    {lists.map((l, i) => (
                        <div key={l.key}>
                            <div className={cx("mb-1.5 text-xs text-faint", i > 0 && "mt-2.5")}>
                                {l.label}
                            </div>
                            <Chips items={brief.criteria.value[l.key]} tone={l.tone} />
                        </div>
                    ))}
                </div>
            );
        }
        case "rubric": {
            const lines = brief.rubric.value;
            if (lines.length === 0) return <Empty>No rubric yet.</Empty>;
            const shares = rubricShares(lines);
            return (
                <div>
                    {lines.map((r, i) => (
                        <div
                            key={`${r.line}-${String(i)}`}
                            className="grid grid-cols-[150px_minmax(0,1fr)_40px] items-center gap-2.5 py-1 text-[13px] max-sm:grid-cols-[110px_minmax(0,1fr)_36px]"
                        >
                            <span className="truncate" title={r.detail || r.line}>
                                {r.line}
                            </span>
                            <span className="h-[5px] overflow-hidden rounded-[3px] bg-soft2">
                                <i
                                    className="block h-full rounded-[3px] bg-acc"
                                    style={{ width: `${String(weightWidth(r.weight, lines))}%` }}
                                />
                            </span>
                            <span className="text-right font-mono text-[12.5px] text-mute">
                                {shares[i]}%
                            </span>
                        </div>
                    ))}
                    <div className="mt-1.5 text-[12.5px] text-mute">
                        Job-related evidence only. A person decides who is contacted.
                    </div>
                </div>
            );
        }
        case "line":
            return (
                <p className="m-0 text-[13.5px]">
                    People scoring <b className="font-mono font-medium">{brief.line.value}</b> or
                    above are proposed to you.
                </p>
            );
        case "guidance":
            return brief.guidance.value.length ? (
                <ul className="m-0 flex list-none flex-col gap-1 p-0 text-[13.5px]">
                    {brief.guidance.value.map((g) => (
                        <li key={g}>{g}</li>
                    ))}
                </ul>
            ) : (
                <Empty>
                    No standing instructions. Tell Parley things like "never mention the salary
                    range".
                </Empty>
            );
        case "autonomy":
            return <p className="m-0 text-[13.5px]">{AUTONOMY_LABELS[rules.autonomy]}</p>;
        case "target":
            return (
                <p className="m-0 text-[13.5px]">
                    About <b className="font-mono font-medium">{rules.target}</b> people in outreach
                    at a time.
                </p>
            );
        case "sequence":
            return (
                <div>
                    <div className="mb-2 text-xs text-faint">{sequenceSummary(rules.sequence)}</div>
                    <SequenceView steps={rules.sequence} />
                </div>
            );
        case "answers":
            // The replies code answers nothing alone under Review everything (app/replies.py).
            return (
                <div>
                    {rules.autonomy === "everything" ? (
                        <div className="mb-1.5 text-xs text-faint">
                            Under Review everything, every answer waits for you.
                        </div>
                    ) : null}
                    {rules.answers.length ? (
                        <Chips
                            items={ANSWER_INTENTS.filter((i) => rules.answers.includes(i.id)).map(
                                (i) => i.label,
                            )}
                        />
                    ) : (
                        <Empty>Every reply comes to you.</Empty>
                    )}
                </div>
            );
        case "handoff":
            return rules.handoff.length ? (
                <Chips items={rules.handoff} />
            ) : (
                <Empty>Only interest and what Parley isn't sure about.</Empty>
            );
        case "credits":
            return (
                <p className="m-0 text-[13.5px]">
                    Up to <b className="font-mono font-medium">{rules.credits}</b> provider credits
                    for finding, enriching and verifying people. A round that reaches the limit
                    stops and asks you first.
                </p>
            );
    }
}

function SectionEditor({
    sectionKey,
    plan,
    title,
    onDone,
    save,
}: {
    sectionKey: PlanPart;
    plan: Plan;
    title: string;
    onDone: () => void;
    save: (value: unknown, seen: Record<string, unknown>) => Promise<unknown>;
}) {
    const [draft, setDraft] = useState<PartDraft>(() => draftOf(sectionKey, plan));
    const [seen, setSeen] = useState(() => seenArgs(sectionKey, plan));
    // The part changed after the editor opened (another tab, or Parley): the latest shows above
    // what the recruiter typed, and the next save goes on top of it.
    const [overtaken, setOvertaken] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const latest = seenArgs(sectionKey, plan);
    if (overtaken && JSON.stringify(latest) !== JSON.stringify(seen)) setSeen(latest);

    async function submit() {
        const problem = sectionProblem(draft);
        if (problem) {
            setError(problem);
            return;
        }
        setError(null);
        setBusy(true);
        try {
            await save(cleanSection(draft), seen);
            onDone();
        } catch (e) {
            if (errorCode(e) === "changed") setOvertaken(true);
            setError(describeError(e, "That change couldn't be saved. Try again."));
            setBusy(false);
        }
    }

    function onKeyDown(event: KeyboardEvent<HTMLFormElement>) {
        if (event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            onDone();
        } else if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            submit().catch(() => undefined);
        }
    }

    return (
        <form
            aria-label={editLabel(title)}
            onSubmit={(e) => {
                e.preventDefault();
                submit().catch(() => undefined);
            }}
            onKeyDown={onKeyDown}
            noValidate
            className="flex min-w-0 flex-col gap-3"
        >
            {overtaken ? (
                <div className="rounded-[10px] border border-line bg-soft px-3 py-2.5">
                    <div className="mb-1.5 text-xs text-faint">Latest</div>
                    <SectionView sectionKey={sectionKey} plan={plan} />
                </div>
            ) : null}
            <EditorFields draft={draft} onChange={setDraft} />
            {error ? (
                <p role="alert" className="m-0 text-[12.5px] text-bad">
                    {error}
                </p>
            ) : null}
            <div className="flex items-center gap-2">
                <span className="mr-auto text-xs text-faint">
                    Esc cancels. Ctrl+Enter or ⌘+Enter saves.
                </span>
                <Button variant="ghost" size="sm" onClick={onDone} disabled={busy}>
                    Cancel
                </Button>
                <Button variant="primary" size="sm" type="submit" busy={busy}>
                    {busy ? "Saving" : "Save"}
                </Button>
            </div>
        </form>
    );
}

const small = cx(inputClass, "py-[7px] text-[13.5px]");

function Labelled({ label, children }: { label: string; children: (id: string) => ReactNode }) {
    const id = useId();
    return (
        <div className="flex flex-col gap-1">
            <label htmlFor={id} className="text-xs font-medium text-mute">
                {label}
            </label>
            {children(id)}
        </div>
    );
}

function ListField({
    label,
    value,
    onChange,
}: {
    label: string;
    value: readonly string[];
    onChange: (next: string[]) => void;
}) {
    // The text is kept as typed, so a blank line in progress isn't swallowed while typing.
    const [text, setText] = useState(() => value.join("\n"));
    return (
        <Labelled label={label}>
            {(id) => (
                <textarea
                    id={id}
                    rows={Math.max(2, Math.min(6, text.split("\n").length + 1))}
                    className={cx(small, "resize-y")}
                    value={text}
                    placeholder="One per line"
                    onChange={(e) => {
                        setText(e.target.value);
                        onChange(linesToList(e.target.value));
                    }}
                />
            )}
        </Labelled>
    );
}

function NumberField({
    label,
    min,
    max,
    value,
    onChange,
}: {
    label: string;
    min: number;
    max: number;
    value: number;
    onChange: (next: number) => void;
}) {
    return (
        <Labelled label={label}>
            {(id) => (
                <input
                    id={id}
                    autoFocus
                    type="number"
                    min={min}
                    max={max}
                    className={cx(small, "w-28 font-mono")}
                    value={Number.isNaN(value) ? "" : String(value)}
                    onChange={(e) => {
                        onChange(numberOr(e.target.value, value));
                    }}
                />
            )}
        </Labelled>
    );
}

function EditorFields({
    draft,
    onChange,
}: {
    draft: PartDraft;
    onChange: (next: PartDraft) => void;
}) {
    switch (draft.key) {
        case "role": {
            const role = draft.value;
            return (
                <div className="grid grid-cols-2 gap-2.5 max-sm:grid-cols-1">
                    {ROLE_FIELDS.map((f) => (
                        <Labelled key={f.key} label={f.label}>
                            {(id) => (
                                <input
                                    id={id}
                                    className={small}
                                    value={role[f.key]}
                                    onChange={(e) => {
                                        onChange({
                                            key: "role",
                                            value: { ...role, [f.key]: e.target.value },
                                        });
                                    }}
                                    autoFocus={f.key === "title"}
                                />
                            )}
                        </Labelled>
                    ))}
                </div>
            );
        }
        case "objective":
            return (
                <Labelled label="What this search should achieve">
                    {(id) => (
                        <textarea
                            id={id}
                            rows={4}
                            autoFocus
                            className={cx(small, "resize-y font-prose text-[15px] leading-[1.55]")}
                            value={draft.value}
                            onChange={(e) => {
                                onChange({ key: "objective", value: e.target.value });
                            }}
                        />
                    )}
                </Labelled>
            );
        case "criteria": {
            const c = draft.value;
            return (
                <div className="grid grid-cols-2 gap-2.5 max-sm:grid-cols-1">
                    {CRITERIA_LISTS.map((l) => (
                        <ListField
                            key={l.key}
                            label={l.label}
                            value={c[l.key]}
                            onChange={(next) => {
                                onChange({ key: "criteria", value: { ...c, [l.key]: next } });
                            }}
                        />
                    ))}
                </div>
            );
        }
        case "rubric": {
            const lines = draft.value;
            const set = (next: typeof lines) => {
                onChange({ key: "rubric", value: next });
            };
            const patch = (i: number, change: Partial<(typeof lines)[number]>) => {
                set(lines.map((l, j) => (j === i ? { ...l, ...change } : l)));
            };
            return (
                <div className="flex flex-col gap-2">
                    {lines.map((l, i) => (
                        <div
                            key={i}
                            className="grid grid-cols-[minmax(0,1fr)_76px_32px] items-center gap-2"
                        >
                            <input
                                aria-label={`Rubric line ${String(i + 1)}`}
                                className={small}
                                value={l.line}
                                onChange={(e) => {
                                    patch(i, { line: e.target.value });
                                }}
                            />
                            <input
                                aria-label={`Weight for line ${String(i + 1)}`}
                                className={cx(small, "font-mono")}
                                type="number"
                                min={0}
                                max={100}
                                value={Number.isNaN(l.weight) ? "" : l.weight}
                                onChange={(e) => {
                                    patch(i, { weight: numberOr(e.target.value, l.weight) });
                                }}
                            />
                            <IconButton
                                label={`Remove line ${String(i + 1)}`}
                                onClick={() => {
                                    set(lines.filter((_, j) => j !== i));
                                }}
                            >
                                <Icon name="x" size={14} />
                            </IconButton>
                        </div>
                    ))}
                    <div className="flex items-center gap-2">
                        <Button
                            size="sm"
                            onClick={() => {
                                set([...lines, { line: "", detail: "", weight: 10 }]);
                            }}
                        >
                            <Icon name="plus" size={13} />
                            Add line
                        </Button>
                        <span className="ml-auto text-xs text-mute">
                            Weights add up to{" "}
                            <b className="font-mono font-medium">{rubricTotal(lines)}</b>. Fit is
                            scaled to 100 either way.
                        </span>
                    </div>
                </div>
            );
        }
        case "line":
            return (
                <NumberField
                    label="Propose people scoring at or above"
                    min={0}
                    max={100}
                    value={draft.value}
                    onChange={(value) => {
                        onChange({ key: "line", value });
                    }}
                />
            );
        case "guidance":
            return (
                <ListField
                    label="Standing instructions for Parley's writing"
                    value={draft.value}
                    onChange={(value) => {
                        onChange({ key: "guidance", value });
                    }}
                />
            );
        case "autonomy":
            return (
                <AutonomyPicker
                    compact
                    label="Autonomy for this search"
                    value={draft.value}
                    onChange={(value) => {
                        onChange({ key: "autonomy", value });
                    }}
                />
            );
        case "target":
            return (
                <NumberField
                    label="People in outreach at a time"
                    min={1}
                    max={200}
                    value={draft.value}
                    onChange={(value) => {
                        onChange({ key: "target", value });
                    }}
                />
            );
        case "sequence":
            return (
                <SequenceFields
                    steps={draft.value}
                    onChange={(value) => {
                        onChange({ key: "sequence", value });
                    }}
                />
            );
        case "answers":
            return (
                <AnswersPicker
                    value={draft.value}
                    onChange={(value) => {
                        onChange({ key: "answers", value });
                    }}
                />
            );
        case "handoff":
            return (
                <ListField
                    label="Hand off when the person"
                    value={draft.value}
                    onChange={(value) => {
                        onChange({ key: "handoff", value });
                    }}
                />
            );
        case "credits":
            return (
                <NumberField
                    label="Provider credits this search may spend"
                    min={0}
                    max={CREDITS_MAX}
                    value={draft.value}
                    onChange={(value) => {
                        onChange({ key: "credits", value });
                    }}
                />
            );
    }
}
