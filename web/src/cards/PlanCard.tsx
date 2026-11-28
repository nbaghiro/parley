/* The plan card (plan 5, d2's memo): the brief section by section, each with who set it last
   and an Edit button, and Start search at the foot while the search is a draft. Editing a
   section runs `edit_section`; Start runs `start`. Both come back with the refreshed card. */

import { useId, useState, type KeyboardEvent, type ReactNode } from "react";

import type { BriefSectionKey } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { Button, IconButton } from "@/ui/Button";
import { Card, CardFooter } from "@/ui/Card";
import { inputClass } from "@/ui/Field";
import { Icon } from "@/ui/Icon";
import { Pill } from "@/ui/Pill";
import { cx } from "@/ui/cx";

import {
  SECTIONS,
  SECTION_TITLES,
  STATUS_LABELS,
  cleanSection,
  linesToList,
  listToLines,
  ownerLabel,
  planSubtitle,
  rubricTotal,
  sectionProblem,
  sequenceSummary,
  toPlanData,
  weightWidth,
  type Criteria,
  type PlanData,
  type Role,
  type RubricLine,
  type Step,
} from "./plan";
import type { CardProps } from "./types";

const FOOTER_NOTES: Record<PlanData["status"], string> = {
  draft: "Nothing runs until you start it.",
  live: "Started. Change any section and Parley uses it from the next run.",
  paused: "Paused. Start it again when you're ready.",
  closed: "This search is closed.",
};

function footerNote(plan: PlanData): string {
  if ((plan.status === "draft" || plan.status === "paused") && plan.missing.length) return `Before starting: ${plan.missing.join(" ")}`;
  return FOOTER_NOTES[plan.status];
}

export function PlanCard({ card, act }: CardProps) {
  const plan = toPlanData(card.data, card.ref);
  const [editing, setEditing] = useState<BriefSectionKey | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canEdit = plan.status !== "closed";

  async function start() {
    setError(null);
    setStarting(true);
    try {
      await act("start");
    } catch (e) {
      setError(describeError(e, "The search couldn't be started. Try again."));
    } finally {
      setStarting(false);
    }
  }

  return (
    <Card label={`Plan: ${plan.title}`} data-card="plan">
      <header className="px-5 pt-4 pb-3">
        <h3 className="m-0 font-prose text-[22px] leading-[1.2] font-medium tracking-[-0.01em]">{plan.title}</h3>
        <p className="mt-1 mb-0 text-[13px] text-mute">{planSubtitle(plan)}</p>
      </header>
      {SECTIONS.map((key) => (
        <PlanSection
          key={key}
          sectionKey={key}
          plan={plan}
          editing={editing === key}
          canEdit={canEdit && (editing === null || editing === key)}
          onEdit={() => setEditing(key)}
          onDone={() => setEditing(null)}
          save={(value) => act("edit_section", { section: key, value })}
        />
      ))}
      {error ? (
        <p role="alert" className="m-0 border-t border-line px-5 py-2.5 text-[13px] text-bad">
          {error}
        </p>
      ) : null}
      <CardFooter note={footerNote(plan)}>
        {plan.status === "draft" || plan.status === "paused" ? (
          <Button
            variant="primary"
            size="sm"
            busy={starting}
            onClick={() => void start()}
            disabled={editing !== null || !plan.canStart}
          >
            <Icon name="play" size={13} />
            {starting ? "Starting" : "Start search"}
          </Button>
        ) : (
          <Pill tone={plan.status === "live" ? "good" : "neutral"}>{STATUS_LABELS[plan.status]}</Pill>
        )}
      </CardFooter>
    </Card>
  );
}

/* ---------- one section ---------- */

function PlanSection({
  sectionKey,
  plan,
  editing,
  canEdit,
  onEdit,
  onDone,
  save,
}: {
  sectionKey: BriefSectionKey;
  plan: PlanData;
  editing: boolean;
  canEdit: boolean;
  onEdit: () => void;
  onDone: () => void;
  save: (value: unknown) => Promise<unknown>;
}) {
  const section = plan.brief[sectionKey];
  const title = SECTION_TITLES[sectionKey];
  const owner = ownerLabel(section.by ?? null, section.at ?? null);
  const headingId = useId();

  return (
    <section
      aria-labelledby={headingId}
      className="grid grid-cols-[140px_minmax(0,1fr)] gap-4 border-t border-line px-5 py-3.5 max-sm:grid-cols-1 max-sm:gap-2"
    >
      <h4 className="m-0 flex flex-col gap-1 text-[13px] font-semibold">
        <span id={headingId}>{title}</span>
        {owner ? (
          <small className="inline-flex items-center gap-1 text-xs font-normal text-faint">
            <Icon name={section.by === "user" ? "user" : "sparkle"} size={11} />
            {owner}
          </small>
        ) : null}
      </h4>
      {editing ? (
        <SectionEditor sectionKey={sectionKey} plan={plan} title={title} onDone={onDone} save={save} />
      ) : (
        <div className="flex min-w-0 items-start gap-2">
          <div className="min-w-0 flex-1">
            <SectionView sectionKey={sectionKey} plan={plan} />
          </div>
          {canEdit ? (
            <IconButton label={`Edit ${title.toLowerCase()}`} onClick={onEdit} className="-mt-1 size-7">
              <Icon name="edit" size={14} />
            </IconButton>
          ) : null}
        </div>
      )}
    </section>
  );
}

function Chips({ items, tone = "plain" }: { items: readonly string[]; tone?: "plain" | "must" | "x" }) {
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

function SectionView({ sectionKey, plan }: { sectionKey: BriefSectionKey; plan: PlanData }) {
  const brief = plan.brief;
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
        <p className="m-0 font-prose text-[15.5px] leading-[1.55]">{brief.objective.value}</p>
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
              <div className={cx("mb-1.5 text-xs text-faint", i > 0 && "mt-2.5")}>{l.label}</div>
              <Chips items={brief.criteria.value[l.key]} tone={l.tone} />
            </div>
          ))}
        </div>
      );
    }
    case "rubric": {
      const lines = brief.rubric.value;
      if (lines.length === 0) return <Empty>No rubric yet.</Empty>;
      return (
        <div>
          {lines.map((r, i) => (
            <div key={`${r.line}-${i}`} className="grid grid-cols-[150px_minmax(0,1fr)_40px] items-center gap-2.5 py-1 text-[13px] max-sm:grid-cols-[110px_minmax(0,1fr)_36px]">
              <span className="truncate" title={r.detail || r.line}>
                {r.line}
              </span>
              <span className="h-[5px] overflow-hidden rounded-[3px] bg-soft2">
                <i className="block h-full rounded-[3px] bg-acc" style={{ width: `${weightWidth(r.weight, lines)}%` }} />
              </span>
              <span className="text-right font-mono text-[12.5px] text-mute">{r.weight}%</span>
            </div>
          ))}
          <div className="mt-1.5 text-[12.5px] text-mute">Job-related evidence only. A person decides who is contacted.</div>
        </div>
      );
    }
    case "line":
      return (
        <p className="m-0 text-[13.5px]">
          People scoring <b className="font-mono font-medium">{brief.line.value}</b> or above are proposed to you.
        </p>
      );
    case "sequence": {
      const steps = brief.sequence.value;
      if (steps.length === 0) return <Empty>No steps yet.</Empty>;
      return (
        <div>
          <div className="mb-2 text-xs text-faint">{sequenceSummary(steps)}</div>
          <ol className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(130px,1fr))] gap-2 p-0">
            {steps.map((s, i) => (
              <li key={i} className="rounded-[10px] border border-line px-2.5 py-[9px] text-[12.5px]">
                <b className="mb-0.5 flex items-center gap-[5px] font-semibold">
                  <Icon name={s.channel === "email" ? "mail" : "linkedin"} size={12} />
                  Day {s.day}
                </b>
                {s.label || (s.channel === "email" ? "Email" : "LinkedIn note")}
              </li>
            ))}
          </ol>
        </div>
      );
    }
    case "handoff":
      return brief.handoff.value.length ? (
        <Chips items={brief.handoff.value} />
      ) : (
        <Empty>Your ground rules decide when Parley hands a conversation to you.</Empty>
      );
  }
}

/* ---------- editors ---------- */

function initialValue(key: BriefSectionKey, plan: PlanData): unknown {
  const value = plan.brief[key].value;
  return structuredClone(value);
}

function SectionEditor({
  sectionKey,
  plan,
  title,
  onDone,
  save,
}: {
  sectionKey: BriefSectionKey;
  plan: PlanData;
  title: string;
  onDone: () => void;
  save: (value: unknown) => Promise<unknown>;
}) {
  const [value, setValue] = useState<unknown>(() => initialValue(sectionKey, plan));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    const problem = sectionProblem(sectionKey, value);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await save(cleanSection(sectionKey, value));
      onDone();
    } catch (e) {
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
      void submit();
    }
  }

  return (
    <form
      aria-label={`Edit ${title.toLowerCase()}`}
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
      onKeyDown={onKeyDown}
      noValidate
      className="flex min-w-0 flex-col gap-3"
    >
      <EditorFields sectionKey={sectionKey} value={value} onChange={setValue} />
      {error ? (
        <p role="alert" className="m-0 text-[12.5px] text-bad">
          {error}
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <span className="mr-auto text-xs text-faint">Esc cancels. Ctrl+Enter or ⌘+Enter saves.</span>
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

function ListField({ label, value, onChange }: { label: string; value: readonly string[]; onChange: (next: string[]) => void }) {
  // The text is kept as typed, so a blank line in progress isn't swallowed while typing.
  const [text, setText] = useState(() => listToLines(value));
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

function numberOr(value: string, fallback: number): number {
  if (value.trim() === "") return Number.NaN;
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

function EditorFields({ sectionKey, value, onChange }: { sectionKey: BriefSectionKey; value: unknown; onChange: (next: unknown) => void }) {
  switch (sectionKey) {
    case "role": {
      const role = value as Role;
      return (
        <div className="grid grid-cols-2 gap-2.5 max-sm:grid-cols-1">
          {ROLE_FIELDS.map((f) => (
            <Labelled key={f.key} label={f.label}>
              {(id) => (
                <input
                  id={id}
                  className={small}
                  value={role[f.key]}
                  onChange={(e) => onChange({ ...role, [f.key]: e.target.value })}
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
              value={String(value ?? "")}
              onChange={(e) => onChange(e.target.value)}
            />
          )}
        </Labelled>
      );
    case "criteria": {
      const c = value as Criteria;
      return (
        <div className="grid grid-cols-2 gap-2.5 max-sm:grid-cols-1">
          {CRITERIA_LISTS.map((l) => (
            <ListField key={l.key} label={l.label} value={c[l.key]} onChange={(next) => onChange({ ...c, [l.key]: next })} />
          ))}
        </div>
      );
    }
    case "rubric": {
      const lines = value as RubricLine[];
      const set = (i: number, patch: Partial<RubricLine>) => onChange(lines.map((l, j) => (j === i ? { ...l, ...patch } : l)));
      return (
        <div className="flex flex-col gap-2">
          {lines.map((l, i) => (
            <div key={i} className="grid grid-cols-[minmax(0,1fr)_76px_32px] items-center gap-2">
              <input aria-label={`Rubric line ${i + 1}`} className={small} value={l.line} onChange={(e) => set(i, { line: e.target.value })} />
              <input
                aria-label={`Weight for line ${i + 1}`}
                className={cx(small, "font-mono")}
                type="number"
                min={0}
                max={100}
                value={Number.isNaN(l.weight) ? "" : l.weight}
                onChange={(e) => set(i, { weight: numberOr(e.target.value, l.weight) })}
              />
              <IconButton label={`Remove line ${i + 1}`} onClick={() => onChange(lines.filter((_, j) => j !== i))}>
                <Icon name="x" size={14} />
              </IconButton>
            </div>
          ))}
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={() => onChange([...lines, { line: "", detail: "", weight: 10 }])}>
              <Icon name="plus" size={13} />
              Add line
            </Button>
            <span className="ml-auto text-xs text-mute">
              Weights add up to <b className="font-mono font-medium">{rubricTotal(lines)}</b>. Fit is scaled to 100 either way.
            </span>
          </div>
        </div>
      );
    }
    case "line":
      return (
        <Labelled label="Propose people scoring at or above">
          {(id) => (
            <input
              id={id}
              autoFocus
              type="number"
              min={0}
              max={100}
              className={cx(small, "w-28 font-mono")}
              value={Number.isNaN(Number(value)) ? "" : String(value)}
              onChange={(e) => onChange(numberOr(e.target.value, Number(value)))}
            />
          )}
        </Labelled>
      );
    case "sequence": {
      const steps = value as Step[];
      const set = (i: number, patch: Partial<Step>) => onChange(steps.map((s, j) => (j === i ? { ...s, ...patch } : s)));
      return (
        <div className="flex flex-col gap-2">
          {steps.map((s, i) => (
            <div key={i} className="grid grid-cols-[72px_120px_minmax(0,1fr)_32px] items-center gap-2 max-sm:grid-cols-[64px_minmax(0,1fr)_32px]">
              <input
                aria-label={`Day for step ${i + 1}`}
                className={cx(small, "font-mono")}
                type="number"
                min={0}
                max={60}
                value={Number.isNaN(s.day) ? "" : s.day}
                onChange={(e) => set(i, { day: numberOr(e.target.value, s.day) })}
              />
              <select
                aria-label={`Channel for step ${i + 1}`}
                className={small}
                value={s.channel}
                onChange={(e) => set(i, { channel: e.target.value === "linkedin" ? "linkedin" : "email" })}
              >
                <option value="email">Email</option>
                <option value="linkedin">LinkedIn</option>
              </select>
              <input
                aria-label={`Label for step ${i + 1}`}
                className={cx(small, "max-sm:col-span-2")}
                value={s.label}
                placeholder="Intro, Follow-up"
                onChange={(e) => set(i, { label: e.target.value })}
              />
              <IconButton label={`Remove step ${i + 1}`} onClick={() => onChange(steps.filter((_, j) => j !== i))}>
                <Icon name="x" size={14} />
              </IconButton>
            </div>
          ))}
          <div>
            <Button
              size="sm"
              onClick={() => {
                const last = steps.length ? Math.max(...steps.map((s) => (Number.isNaN(s.day) ? 0 : s.day))) : -3;
                onChange([...steps, { day: Math.min(60, last + 3), channel: "email", label: "Follow-up" }]);
              }}
            >
              <Icon name="plus" size={13} />
              Add step
            </Button>
          </div>
          <p className="m-0 text-xs text-mute">LinkedIn steps are drafted for you to send from your own LinkedIn.</p>
        </div>
      );
    }
    case "handoff":
      return <ListField label="Hand off when the person" value={value as string[]} onChange={onChange} />;
  }
}
