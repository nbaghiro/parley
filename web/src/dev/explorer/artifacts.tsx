/* Prototype chat artifacts for the explorer, built on the app's own Card and Button so a chosen one
   can move into src/cards with a loader and actions. State is local; nothing calls the API. */

import { useState, type ReactNode } from "react";

import { Avatar } from "@/ui/Avatar";
import { Button } from "@/ui/Button";
import { Card, CardBody, CardFooter, CardHeader } from "@/ui/Card";
import { cx } from "@/ui/cx";
import { FitScore } from "@/ui/FitScore";
import { Icon, type IconName } from "@/ui/Icon";
import { Mark } from "@/ui/Mark";

import { useItem } from "./storeContext";

/** Done state for an action, shared with the full-app playground when the artifact names its item. */
function useDone(item?: string) {
  const [stored, markStored] = useItem(item);
  const [message, setMessage] = useState<string | null>(null);
  return {
    done: message ?? (stored ? "Done" : null),
    mark: (text: string) => {
      setMessage(text);
      markStored();
    },
  };
}

/** Live steps while a role works. Collapses to one line once finished. */
export function RunCard({
  role,
  search,
  steps,
  active,
}: {
  role: string;
  search: string;
  steps: string[];
  active: string;
}) {
  const [finished, setFinished] = useState(false);
  if (finished) {
    return (
      <p className="mt-3 flex items-center gap-2 text-[13px] text-mute">
        <span className="text-good">
          <Icon name="check" size={14} />
        </span>
        {role} finished: {steps.length + 1} steps
        <button
          type="button"
          className="cursor-pointer border-0 bg-transparent p-0 text-[13px] text-faint underline"
          onClick={() => setFinished(false)}
        >
          Show
        </button>
      </p>
    );
  }
  return (
    <Card label={`${role} is working`}>
      <CardHeader icon={<Icon name="sparkle" />} title={`${role} is working`} sub={search} />
      <CardBody className="flex flex-col gap-1.5 text-[13px]">
        {steps.map((s) => (
          <span key={s} className="flex items-center gap-2 text-mute">
            <span className="text-good">
              <Icon name="check" size={14} />
            </span>
            {s}
          </span>
        ))}
        <span className="flex items-center gap-2">
          <Icon name="clock" size={14} />
          {active}
        </span>
      </CardBody>
      <div className="mx-4 mb-3 h-[3px] overflow-hidden rounded-full bg-soft2">
        <i className="block h-full w-[63%] rounded-full bg-ink" />
      </div>
      <CardFooter note="Keeps working if you leave this page">
        <Button size="sm" variant="ghost" onClick={() => setFinished(true)}>
          See it finished
        </Button>
      </CardFooter>
    </Card>
  );
}

/** A change to the plan with the evidence behind it. Never applied without a yes. */
export function ProposalCard({
  title,
  search,
  from,
  to,
  why,
  effect,
  item,
}: {
  item?: string;
  title: string;
  search: string;
  from: string;
  to: string;
  why: string;
  effect: string;
}) {
  const { done, mark } = useDone(item);
  return (
    <Card need={!done} label={title}>
      <CardHeader need={!done} icon={<Icon name="edit" />} title={title} right={search} />
      <CardBody>
        <div className="mb-2 flex items-center gap-3 text-[14px]">
          <span className="text-mute line-through decoration-line2">{from}</span>
          <Icon name="arrowRight" size={14} />
          <b className="font-semibold">{to}</b>
        </div>
        <p className="m-0 font-prose text-[14.5px] leading-[1.55] text-mute">{why}</p>
      </CardBody>
      <CardFooter note={done ?? effect}>
        {done ? null : (
          <>
            <Button size="sm" variant="ghost" onClick={() => mark("Dismissed. The plan stays as it is.")}>
              Dismiss
            </Button>
            <Button size="sm" variant="primary" onClick={() => mark(`Applied. ${to} from the next run.`)}>
              Apply
            </Button>
          </>
        )}
      </CardFooter>
    </Card>
  );
}

/** One question, answered with a tap. */
export function QuickChoiceCard({ question, options, item }: { question: string; options: string[]; item?: string }) {
  const [picked, setPickedLocal] = useState<string | null>(null);
  const [, markItem] = useItem(item);
  const setPicked = (o: string) => {
    setPickedLocal(o);
    markItem();
  };
  return (
    <Card label={question}>
      <CardHeader icon={<Icon name="message" />} title={question} />
      <CardBody className="flex flex-wrap gap-2">
        {options.map((o) => (
          <button
            key={o}
            type="button"
            onClick={() => setPicked(o)}
            className={cx(
              "cursor-pointer rounded-full border px-3 py-1.5 text-[13px]",
              picked === o ? "border-pri bg-pri text-pri-ink" : "border-line2 bg-card text-ink hover:border-faint",
            )}
          >
            {o}
          </button>
        ))}
      </CardBody>
      {picked ? <CardFooter note={`You answered: ${picked}. Parley updates the plan.`} /> : null}
    </Card>
  );
}

type Person = { name: string; line: string; fit: number };

/** Two or three people side by side on the plan's rubric lines. */
export function CompareCard({
  people,
  rows,
}: {
  people: Person[];
  rows: { label: string; values: { text: string; met: boolean }[] }[];
}) {
  return (
    <Card label="Compare">
      <CardHeader icon={<Icon name="users" />} title="Side by side" sub="on your plan's lines" />
      <div
        className="grid text-[13px]"
        style={{ gridTemplateColumns: `minmax(0,1.1fr) repeat(${people.length}, minmax(0,1fr))` }}
      >
        <span className="border-t border-line px-4 py-2.5" />
        {people.map((p) => (
          <span key={p.name} className="flex items-center gap-2 border-t border-line px-3 py-2.5">
            <Avatar name={p.name} size="sm" />
            <span className="min-w-0">
              <b className="block truncate font-medium">{p.name}</b>
              <span className="font-mono text-[12px] text-mute">{p.fit}</span>
            </span>
          </span>
        ))}
        {rows.map((r) => (
          <Row key={r.label} label={r.label}>
            {r.values.map((v) => (
              <span
                key={v.text}
                className={cx(
                  "flex items-center gap-1.5 border-t border-line px-3 py-2",
                  v.met ? "text-ink" : "text-faint",
                )}
              >
                <Icon name={v.met ? "check" : "x"} size={13} />
                {v.text}
              </span>
            ))}
          </Row>
        ))}
      </div>
    </Card>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <span className="border-t border-line px-4 py-2 text-mute">{label}</span>
      {children}
    </>
  );
}

/** Where one person is in the outreach, across email and LinkedIn. */
export function SequenceCard({
  name,
  state,
  steps,
}: {
  name: string;
  state: string;
  steps: { label: string; when: string; done: boolean; icon: IconName }[];
}) {
  return (
    <Card label={`Sequence for ${name}`}>
      <CardHeader icon={<Avatar name={name} size="sm" />} title={name} right={state} />
      <div
        className="grid gap-3 px-4 pt-1 pb-4"
        style={{ gridTemplateColumns: `repeat(${steps.length}, minmax(0,1fr))` }}
      >
        {steps.map((s) => (
          <span key={s.label} className={cx("border-t-2 pt-2 text-[13px]", s.done ? "border-ink" : "border-line2")}>
            <span className="flex items-center gap-1.5 font-medium">
              <Icon name={s.icon} size={13} />
              {s.label}
            </span>
            <span className="block text-[12px] text-mute">{s.when}</span>
          </span>
        ))}
      </div>
    </Card>
  );
}

/** Something Parley did on its own, with a short window to reverse it. */
export function DoneUndo({ text }: { text: string }) {
  const [undone, setUndone] = useState(false);
  return (
    <div className="mt-3 flex items-center gap-2.5 rounded-[12px] border border-line bg-card px-3.5 py-2.5 text-[13.5px]">
      <span className={undone ? "text-faint" : "text-good"}>
        <Icon name={undone ? "x" : "check"} size={14} />
      </span>
      <span className={cx("flex-1", undone && "text-mute line-through")}>{text}</span>
      <Button size="sm" variant={undone ? "ghost" : "default"} onClick={() => setUndone((u) => !u)}>
        {undone ? "Redo" : "Undo"}
      </Button>
    </div>
  );
}

export type DigestLine = {
  icon: IconName;
  title: string;
  sub: string;
  action?: string;
  done?: string;
  item?: string;
  onOpen?: () => void;
};

/** The morning brief as one composed artifact: decide, consider, know. */
export function DigestCard({
  time,
  headline,
  decide,
  suggested,
  week,
}: {
  time: string;
  headline: string;
  decide: DigestLine[];
  suggested: DigestLine[];
  week: { label: string; sub: string; trend: number[] };
}) {
  return (
    <section aria-label="Morning brief" className="overflow-hidden rounded-[16px] border border-line bg-card">
      <div className="px-5 pt-4 pb-3">
        <div className="mb-1.5 flex items-center gap-2 text-[13px]">
          <Mark size={20} fg="var(--ink)" />
          <b className="font-semibold">Parley</b>
          <span className="text-mute">Morning brief</span>
          <time className="ml-auto font-mono text-xs text-faint">{time}</time>
        </div>
        <p className="m-0 font-prose text-[21px] leading-[1.3] tracking-[-0.01em]">{headline}</p>
      </div>
      <DigestSection title="Decide" lines={decide} />
      <DigestSection title="Suggested" lines={suggested} />
      <div className="border-t border-line">
        <p className="m-0 px-5 pt-2.5 pb-1 text-[12.5px] font-medium text-mute">This week</p>
        <div className="flex items-center gap-3 px-5 pt-1 pb-3.5 text-[14px]">
          <span className="flex-1">
            {week.label}
            <span className="block text-[12.5px] text-mute">{week.sub}</span>
          </span>
          <span aria-hidden="true" className="flex h-7 items-end gap-[3px]">
            {week.trend.map((h, i) => (
              <i key={i} className="w-[6px] rounded-[2px] bg-acc opacity-75" style={{ height: `${h}%` }} />
            ))}
          </span>
        </div>
      </div>
    </section>
  );
}

function DigestSection({ title, lines }: { title: string; lines: DigestLine[] }) {
  return (
    <div className="border-t border-line">
      <p className="m-0 px-5 pt-2.5 pb-1 text-[12.5px] font-medium text-mute">{title}</p>
      {lines.map((l) => (
        <DigestRow key={l.title} line={l} />
      ))}
    </div>
  );
}

function DigestRow({ line }: { line: DigestLine }) {
  const { done, mark } = useDone(line.done ? line.item : undefined);
  return (
    <div className="flex items-center gap-3 border-t border-line px-5 py-2.5 text-[14px] first-of-type:border-t-0">
      <span className="text-mute">
        <Icon name={line.icon} size={16} />
      </span>
      <span className="min-w-0 flex-1">
        {line.title}
        <span className="block text-[12.5px] text-mute">{line.sub}</span>
      </span>
      {line.action ? (
        <Button
          size="sm"
          variant={done ? "ghost" : line.done ? "primary" : "default"}
          disabled={!!done}
          onClick={() => (line.done ? mark(line.done) : line.onOpen?.())}
        >
          {done ?? line.action}
        </Button>
      ) : null}
    </div>
  );
}

export type LedgerStep = {
  time: string;
  text: string;
  role: string;
  strong?: boolean;
  asks?: boolean;
  card?: ReactNode;
  detail?: string;
};

/** Background work as a quiet timeline; only steps that need a decision open into a card. */
export function Ledger({ steps }: { steps: LedgerStep[] }) {
  return (
    <ol className="relative m-0 mt-2 flex list-none flex-col gap-3.5 p-0 pl-7 before:absolute before:top-1.5 before:bottom-1.5 before:left-[9px] before:w-px before:bg-line2">
      {steps.map((s) => (
        <LedgerItem key={`${s.time}-${s.text}`} step={s} />
      ))}
    </ol>
  );
}

function LedgerItem({ step }: { step: LedgerStep }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="relative">
      <span
        aria-hidden="true"
        className={cx(
          "absolute top-[6px] -left-[23px] size-[9px] rounded-full border-[1.5px]",
          step.asks ? "border-hl-ink bg-hl" : step.strong ? "border-ink bg-ink" : "border-faint bg-bg",
        )}
      />
      <button
        type="button"
        disabled={!step.detail}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-baseline gap-2.5 border-0 bg-transparent p-0 text-left text-[13.5px] text-ink enabled:cursor-pointer"
      >
        <time className="w-11 flex-none font-mono text-[11.5px] text-faint">{step.time}</time>
        <span className={cx("flex-1", step.asks && "font-medium")}>{step.text}</span>
        <span className="text-[12px] whitespace-nowrap text-faint">{step.role}</span>
      </button>
      {open && step.detail ? <p className="m-0 mt-1 pl-[54px] text-[13px] text-mute">{step.detail}</p> : null}
      {step.card ? <div className="pl-[54px] max-sm:pl-0">{step.card}</div> : null}
    </li>
  );
}

/** A compact shortlist for the ledger and digest, using the app's FitScore. */
export function MiniShortlist({
  people,
  onApprove,
  item,
}: {
  people: Person[];
  onApprove?: () => void;
  item?: string;
}) {
  const { done, mark } = useDone(item);
  return (
    <Card need={!done} label="Shortlist">
      {people.map((p, i) => (
        <div
          key={p.name}
          className={cx(
            "grid grid-cols-[30px_minmax(0,1fr)_auto] items-center gap-3 px-4 py-2.5",
            i > 0 && "border-t border-line",
          )}
        >
          <Avatar name={p.name} />
          <span className="min-w-0">
            <b className="block text-[13.5px] font-medium">{p.name}</b>
            <span className="block truncate text-[12.5px] text-mute">{p.line}</span>
          </span>
          <FitScore score={p.fit} />
        </div>
      ))}
      <CardFooter note={done ?? `${people.length} clear your bar`}>
        {done ? null : (
          <Button
            size="sm"
            variant="primary"
            onClick={() => {
              mark(`${people.length} approved. Parley is drafting their intros.`);
              onApprove?.();
            }}
          >
            Approve all
          </Button>
        )}
      </CardFooter>
    </Card>
  );
}
