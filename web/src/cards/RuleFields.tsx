/* Editors for the rules a search runs on, shared by Ground rules (the recruiter's defaults) and
   the plan card (one search's overrides): the autonomy level, the sequence, and which replies
   Parley may answer alone. */

import {
    AUTONOMY,
    ANSWER_INTENTS,
    numberOr,
    type AnswerIntent,
    type Autonomy,
    type Step,
} from "@/lib/rules";
import { Button, IconButton } from "@/ui/Button";
import { inputClass } from "@/ui/Field";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

const small = cx(inputClass, "py-[7px] text-[13.5px]");

export function AutonomyPicker({
    value,
    onChange,
    label = "Autonomy",
    compact = false,
}: {
    value: Autonomy;
    onChange: (next: Autonomy) => void;
    label?: string;
    compact?: boolean;
}) {
    return (
        <div
            role="radiogroup"
            aria-label={label}
            className={cx(
                "grid gap-2.5",
                compact ? "grid-cols-1" : "grid-cols-3 max-md:grid-cols-1",
            )}
        >
            {AUTONOMY.map((option) => {
                const on = value === option.id;
                return (
                    <button
                        key={option.id}
                        type="button"
                        role="radio"
                        aria-checked={on}
                        onClick={() => {
                            onChange(option.id);
                        }}
                        className={cx(
                            "cursor-pointer rounded-xl border bg-card p-3.5 text-left text-[12.5px] leading-[1.45] text-mute",
                            on
                                ? "border-pri shadow-[0_0_0_1px_var(--pri)]"
                                : "border-line hover:border-line2",
                        )}
                    >
                        <b className="mb-1.5 flex items-center gap-2 text-[13.5px] font-semibold text-ink">
                            <span
                                aria-hidden="true"
                                className={cx(
                                    "size-3.5 flex-none rounded-full border-line2",
                                    on ? "border-4 border-pri" : "border-[1.5px]",
                                )}
                            />
                            {option.label}
                        </b>
                        {option.desc}
                    </button>
                );
            })}
        </div>
    );
}

export function SequenceFields({
    steps,
    onChange,
}: {
    steps: Step[];
    onChange: (next: Step[]) => void;
}) {
    const set = (i: number, patch: Partial<Step>) => {
        onChange(steps.map((s, j) => (j === i ? { ...s, ...patch } : s)));
    };
    return (
        <div className="flex flex-col gap-2">
            {steps.map((s, i) => (
                <div
                    key={i}
                    className="grid grid-cols-[72px_150px_minmax(0,1fr)_32px] items-center gap-2 max-sm:grid-cols-[64px_minmax(0,1fr)_32px]"
                >
                    <input
                        aria-label={`Day for step ${String(i + 1)}`}
                        className={cx(small, "font-mono")}
                        type="number"
                        min={0}
                        max={60}
                        value={Number.isNaN(s.day) ? "" : s.day}
                        onChange={(e) => {
                            set(i, { day: numberOr(e.target.value, s.day) });
                        }}
                    />
                    <select
                        aria-label={`Channel for step ${String(i + 1)}`}
                        className={small}
                        value={s.channel === "email" ? "email" : s.inmail ? "inmail" : "linkedin"}
                        onChange={(e) => {
                            const value = e.target.value;
                            set(i, {
                                channel: value === "email" ? "email" : "linkedin",
                                inmail: value === "inmail",
                            });
                        }}
                    >
                        <option value="email">Email</option>
                        <option value="linkedin">LinkedIn note</option>
                        <option value="inmail">LinkedIn InMail</option>
                    </select>
                    <input
                        aria-label={`Label for step ${String(i + 1)}`}
                        className={cx(small, "max-sm:col-span-2")}
                        value={s.label}
                        placeholder="Intro, Follow-up"
                        onChange={(e) => {
                            set(i, { label: e.target.value });
                        }}
                    />
                    <IconButton
                        label={`Remove step ${String(i + 1)}`}
                        onClick={() => {
                            onChange(steps.filter((_, j) => j !== i));
                        }}
                    >
                        <Icon name="x" size={14} />
                    </IconButton>
                </div>
            ))}
            <div>
                <Button
                    size="sm"
                    onClick={() => {
                        const last = steps.length
                            ? Math.max(...steps.map((s) => (Number.isNaN(s.day) ? 0 : s.day)))
                            : -3;
                        onChange([
                            ...steps,
                            {
                                day: Math.min(60, last + 3),
                                channel: "email",
                                label: "Follow-up",
                                inmail: false,
                            },
                        ]);
                    }}
                >
                    <Icon name="plus" size={13} />
                    Add step
                </Button>
            </div>
            <p className="m-0 text-xs text-mute">
                A reply stops the steps that are left. LinkedIn notes and InMails are drafted for
                you to send from your own LinkedIn.
            </p>
        </div>
    );
}

export function SequenceView({ steps }: { steps: readonly Step[] }) {
    if (steps.length === 0) return <p className="m-0 text-[13.5px] text-faint">No steps yet.</p>;
    return (
        <ol className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(130px,1fr))] gap-2 p-0">
            {steps.map((s, i) => (
                <li
                    key={i}
                    className="rounded-[10px] border border-line px-2.5 py-[9px] text-[12.5px]"
                >
                    <b className="mb-0.5 flex items-center gap-[5px] font-semibold">
                        <Icon name={s.channel === "email" ? "mail" : "linkedin"} size={12} />
                        Day {s.day}
                    </b>
                    {s.label ||
                        (s.channel === "email"
                            ? "Email"
                            : s.inmail
                              ? "LinkedIn InMail"
                              : "LinkedIn note")}
                </li>
            ))}
        </ol>
    );
}

export function AnswersPicker({
    value,
    onChange,
}: {
    value: readonly AnswerIntent[];
    onChange: (next: AnswerIntent[]) => void;
}) {
    return (
        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
            <legend className="sr-only">Replies Parley answers alone</legend>
            {ANSWER_INTENTS.map((intent) => {
                const on = value.includes(intent.id);
                return (
                    <label
                        key={intent.id}
                        className="flex cursor-pointer items-start gap-2.5 text-[13.5px]"
                    >
                        <input
                            type="checkbox"
                            checked={on}
                            className="mt-[3px] accent-[var(--pri)]"
                            onChange={() => {
                                onChange(
                                    on
                                        ? value.filter((v) => v !== intent.id)
                                        : [...value, intent.id],
                                );
                            }}
                        />
                        <span>
                            <b className="font-medium">{intent.label}</b>
                            <small className="block text-[12.5px] text-mute">{intent.desc}</small>
                        </span>
                    </label>
                );
            })}
        </fieldset>
    );
}
