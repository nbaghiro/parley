/* "About this search" (d2's searchCtx): the brief at a glance in the context panel. The plan
   card is where it's edited; this is for reading while the conversation stays in view. */

import { useState } from "react";

import { STATUS_LABELS, ownerLabel, sequenceSummary, toBrief, weightWidth } from "@/cards/plan";
import type { Author, Search } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { Button } from "@/ui/Button";
import { ContextPanel, PanelSection } from "@/ui/ContextPanel";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

function Owner({ by, at }: { by: Author | null | undefined; at: string | null | undefined }) {
  const label = ownerLabel(by ?? null, at ?? null);
  if (!label) return null;
  return (
    <>
      <Icon name={by === "user" ? "lock" : "sparkle"} size={11} />
      {label}
    </>
  );
}

function Chips({ items, must = false }: { items: readonly string[]; must?: boolean }) {
  return (
    <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
      {items.map((x) => (
        <li key={x} className={cx("rounded-lg border bg-card px-[9px] py-1 text-[12.5px]", must ? "border-line2 font-medium" : "border-line")}>
          {x}
        </li>
      ))}
    </ul>
  );
}

type Props = {
  state: { status: "loading" } | { status: "failed"; error: unknown } | { status: "ready"; search: Search };
  onRetry: () => void;
  onClose: () => void;
  /** Closes the search (PATCH status closed); resolves true once the API has. */
  onCloseSearch?: () => Promise<boolean>;
  closing?: boolean;
  /** Why the last change of status failed; shown here while the panel covers the page. */
  closeError?: string | null;
};

export function AboutSearch({ state, onRetry, onClose, onCloseSearch, closing = false, closeError = null }: Props) {
  return (
    <ContextPanel title="About this search" onClose={onClose}>
      {state.status === "loading" ? (
        <p aria-busy="true" className="text-[13px] text-mute">
          Loading the search.
        </p>
      ) : state.status === "failed" ? (
        <div className="flex flex-col items-start gap-2">
          <p role="alert" className="m-0 text-[13px] text-mute">
            {describeError(state.error, "This search couldn't be loaded.")}
          </p>
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : (
        <>
          <Details search={state.search} />
          {state.search.status !== "closed" && onCloseSearch ? <CloseSearch onConfirm={onCloseSearch} busy={closing} error={closeError} /> : null}
        </>
      )}
    </ContextPanel>
  );
}

function Details({ search }: { search: Search }) {
  const brief = toBrief(search.brief);
  const role = brief.role.value;
  const c = brief.criteria.value;
  const rubric = brief.rubric.value;
  const steps = brief.sequence.value;
  return (
    <>
      <PanelSection title="Objective" owner={<Owner by={brief.objective.by} at={brief.objective.at} />}>
        <p className="m-0 font-prose text-base leading-[1.5]">{brief.objective.value || "No objective yet."}</p>
      </PanelSection>
      <PanelSection title="Role" owner={<Owner by={brief.role.by} at={brief.role.at} />}>
        <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-[7px] text-[13px]">
          <dt className="text-mute">Status</dt>
          <dd className="m-0 text-right">{STATUS_LABELS[search.status]}</dd>
          {(
            [
              ["Title", role.title],
              ["Company", role.company],
              ["Location", role.location],
              ["Level", role.level],
              ["Salary", role.salary],
            ] as const
          )
            .filter(([, v]) => v)
            .map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-mute">{k}</dt>
                <dd className="m-0 text-right">{v}</dd>
              </div>
            ))}
          <dt className="text-mute">Fit line</dt>
          <dd className="m-0 text-right font-mono">{brief.line.value}</dd>
        </dl>
      </PanelSection>
      <PanelSection title="Must have" owner={<Owner by={brief.criteria.by} at={brief.criteria.at} />}>
        {c.must.length ? <Chips items={c.must} must /> : <p className="m-0 text-[13px] text-faint">None yet.</p>}
        {c.nice.length ? (
          <>
            <h4 className="mt-3.5 mb-2.5 text-[12.5px] font-medium text-faint">Nice to have</h4>
            <Chips items={c.nice} />
          </>
        ) : null}
      </PanelSection>
      <PanelSection title="Scoring rubric" owner={<Owner by={brief.rubric.by} at={brief.rubric.at} />}>
        {rubric.length ? (
          rubric.map((r, i) => (
            <div key={i} className="grid grid-cols-[130px_minmax(0,1fr)_36px] items-center gap-2.5 py-1 text-[13px]">
              <span className="truncate">{r.line}</span>
              <span className="h-[5px] overflow-hidden rounded-[3px] bg-soft2">
                <i className="block h-full rounded-[3px] bg-acc" style={{ width: `${weightWidth(r.weight, rubric)}%` }} />
              </span>
              <span className="text-right font-mono text-[12.5px] text-mute">{r.weight}%</span>
            </div>
          ))
        ) : (
          <p className="m-0 text-[13px] text-faint">No rubric yet.</p>
        )}
      </PanelSection>
      <PanelSection title="Sequence" owner={sequenceSummary(steps)}>
        {steps.map((s, i) => (
          <div key={i} className="grid grid-cols-[24px_minmax(0,1fr)_auto] items-center gap-2.5 py-1.5 text-[13px]">
            <span className="grid size-6 place-items-center rounded-[7px] border border-line text-mute">
              <Icon name={s.channel === "email" ? "mail" : "linkedin"} size={12} />
            </span>
            <span>{s.label || (s.channel === "email" ? "Email" : "LinkedIn note")}</span>
            <span className="font-mono text-xs text-faint">day {s.day}</span>
          </div>
        ))}
      </PanelSection>
      {brief.handoff.value.length ? (
        <PanelSection title="Hand off when" owner={<Owner by={brief.handoff.by} at={brief.handoff.at} />}>
          <Chips items={brief.handoff.value} />
        </PanelSection>
      ) : null}
    </>
  );
}

/** Closing a search asks first: the API never reopens a closed search. */
function CloseSearch({ onConfirm, busy, error }: { onConfirm: () => Promise<boolean>; busy: boolean; error: string | null }) {
  const [asking, setAsking] = useState(false);
  return (
    <PanelSection title="Close this search">
      {asking ? (
        <div role="group" aria-label="Confirm closing the search" className="flex flex-col gap-2.5">
          <p className="m-0 text-[13px] text-ink">
            Close this search? Parley stops finding people for it and nothing more is sent from it. A closed search can't be
            opened again.
          </p>
          {error ? (
            <p role="alert" className="m-0 text-[13px] text-bad">
              {error}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => setAsking(false)}>
              Keep it open
            </Button>
            <Button
              size="sm"
              busy={busy}
              onClick={async () => {
                if (await onConfirm()) setAsking(false);
              }}
            >
              Close search
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex items-center justify-between gap-3">
          <p className="m-0 text-[13px] text-mute">When the role is filled or called off.</p>
          <Button size="sm" onClick={() => setAsking(true)}>
            Close search
          </Button>
        </div>
      )}
    </PanelSection>
  );
}
