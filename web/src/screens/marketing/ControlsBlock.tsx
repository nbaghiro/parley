/* The home page's "Decisions stay with you" controls: a numbered list on the left, the selected
   control's product snippet large on the right. A thin line under the current step fills over
   the time it's shown, like the roles card above. */

import type { IconName } from "@/ui/Icon";

import { useAutoStep } from "./autoStep";
import { ControlArt } from "./ControlArt";

const STEP_MS = 4200;

const CONTROLS: { title: string; body: string; icon: IconName }[] = [
    {
        title: "Approval",
        body: "Nothing sends until you approve it. You can loosen this per search once you trust the drafts.",
        icon: "check",
    },
    {
        title: "Your accounts",
        body: "Emails go out from your own Gmail, within daily limits and outside quiet hours you set. You send the LinkedIn notes and InMails Parley drafts from your own account.",
        icon: "mail",
    },
    {
        title: "Where people came from",
        body: "Every candidate shows its source, and anyone who opts out is never contacted again.",
        icon: "layers",
    },
    {
        title: "Hand-offs",
        body: "When a candidate asks about pay or wants to talk to a person, Parley stops and hands the thread to you.",
        icon: "handoff",
    },
];

export function ControlsBlock() {
    const { at, setAt, held, holdProps } = useAutoStep(CONTROLS.length, STEP_MS);
    const current = CONTROLS[at] ?? CONTROLS[0];
    if (!current) return null;

    return (
        <div className="cb-list" {...holdProps}>
            <ol>
                {CONTROLS.map((c, i) => (
                    <li key={c.title}>
                        <button
                            type="button"
                            aria-pressed={i === at}
                            onClick={() => {
                                setAt(i);
                            }}
                            style={i === at ? { "--run": `${String(STEP_MS)}ms` } : undefined}
                        >
                            <span className="cb-n">0{i + 1}</span>
                            <span>
                                <span className="cb-t">{c.title}</span>
                                <span className="cb-b">{c.body}</span>
                            </span>
                            {i === at && !held ? (
                                <i className="cb-run" aria-hidden="true" key={at} />
                            ) : null}
                        </button>
                    </li>
                ))}
            </ol>
            <div className="cb-stage" key={current.title}>
                <ControlArt title={current.title} />
            </div>
        </div>
    );
}
