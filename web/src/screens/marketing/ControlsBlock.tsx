/* The home page's "Decisions stay with you" controls: a numbered list on the left, the selected
   control's product snippet large on the right. A thin line under the current step fills over
   the time it's shown, like the roles card above. */

import { useEffect, useState, type CSSProperties } from "react";

import { ControlArt } from "@/screens/marketing/ControlArt";
import { CONTROLS } from "@/screens/marketing/copy";

const STEP_MS = 4200;

/* List: the four controls as a numbered list on the left, the selected one's snippet large on
   the right. Steps on its own; pauses while the pointer or focus is on it. */
function List() {
  const [at, setAt] = useState(0);
  const [held, setHeld] = useState(false);

  useEffect(() => {
    if (held || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const t = window.setTimeout(() => setAt((i) => (i + 1) % CONTROLS.length), STEP_MS);
    return () => window.clearTimeout(t);
  }, [at, held]);

  const current = CONTROLS[at] ?? CONTROLS[0];
  if (!current) return null;

  return (
    <div
      className="cb-list"
      onMouseEnter={() => setHeld(true)}
      onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
    >
      <ol>
        {CONTROLS.map((c, i) => (
          <li key={c.title}>
            <button
              type="button"
              aria-pressed={i === at}
              onClick={() => setAt(i)}
              style={i === at ? ({ "--run": `${STEP_MS}ms` } as CSSProperties) : undefined}
            >
              <span className="cb-n">0{i + 1}</span>
              <span>
                <span className="cb-t">{c.title}</span>
                <span className="cb-b">{c.body}</span>
              </span>
              {i === at && !held ? <i className="cb-run" aria-hidden="true" key={at} /> : null}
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

export function ControlsBlock() {
  return <List />;
}
