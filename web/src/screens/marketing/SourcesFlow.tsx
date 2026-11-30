/* "Works with what you already use": an 8-second loop drawn like a small diagram. Each source
   lights up and sends a candidate along a curve into Parley, Parley counts them as it scores, and
   the three who clear the bar drop into the shortlist. The tokens move with SVG animation on one
   clock; the tiles, the counter and the rows use CSS animations timed to the same cycle. Hovering
   pauses it, reduced motion shows the finished shortlist, and narrow screens stack it. Sample
   people only. */

import { useRef, useState, type CSSProperties, type ReactElement } from "react";

import { SOURCES } from "@/screens/marketing/copy";
import { Gmail, Lettermark, LinkedIn, ProfilePdf, SalesNavigator } from "@/screens/marketing/SourceLogos";
import { MarkTile } from "@/ui/Mark";

import "./flow.css";

const SOURCE_LOGOS: Record<string, () => ReactElement> = {
  Gmail,
  "People Data Labs": () => <Lettermark text="pdl" bg="#1b1b1a" fg="#fff" size={8.5} />,
  Apollo: () => <Lettermark text="A" bg="#FFD23F" fg="#1b1b1a" size={13} />,
  "LinkedIn Recruiter exports": LinkedIn,
  "Sales Navigator exports": SalesNavigator,
  "LinkedIn profile PDFs": ProfilePdf,
};

const CYCLE = 8; // seconds
const TRAVEL = 1.1;

const INCOMING = [
  { initials: "MO", hue: 42 },
  { initials: "JT", hue: 200 },
  { initials: "DR", hue: 16 },
  { initials: "AS", hue: 150 },
  { initials: "PN", hue: 232 },
  { initials: "LB", hue: 270 },
];

const SHORTLIST = [
  { initials: "MO", name: "Maya Okafor", fit: 92, hue: 42 },
  { initials: "DR", name: "Daniel Reyes", fit: 87, hue: 16 },
  { initials: "PN", name: "Priya Natarajan", fit: 81, hue: 232 },
];

/* Layout in the 1000 x 320 design the SVG and the tiles share. */
const TILE_Y = (i: number) => 15 + 50 * i;
const HUB = { x: 430, y: 100, w: 140, h: 120 };
const LIST_X = 700;
const MID = 160;

const departs = (i: number) => 0.2 + i * 0.32;
const outDeparts = (j: number) => 4.2 + j * 0.25;
const ROW_AT = (r: number) => 4.9 + r * 0.3;

const f = (t: number) => (t / CYCLE).toFixed(4);

function Token({
  path,
  at,
  travel,
  initials,
  hue,
}: {
  path: string;
  at: number;
  travel: number;
  initials: string;
  hue: number;
}) {
  const end = at + travel;
  return (
    <g className="sf-token" opacity="0">
      <circle r="11" fill={`hsl(${hue} 45% 90%)`} stroke="#fff" strokeWidth="2" />
      <text dy="0.35em" textAnchor="middle" fontSize="8.5" fontWeight="600" fill={`hsl(${hue} 45% 30%)`}>
        {initials}
      </text>
      <animateMotion
        dur={`${CYCLE}s`}
        repeatCount="indefinite"
        path={path}
        keyPoints="0;0;1;1"
        keyTimes={`0;${f(at)};${f(end)};1`}
        calcMode="spline"
        keySplines="0 0 1 1;.45 0 .25 1;0 0 1 1"
      />
      <animate
        attributeName="opacity"
        dur={`${CYCLE}s`}
        repeatCount="indefinite"
        values="0;0;1;1;0;0"
        keyTimes={`0;${f(at)};${f(at + 0.08)};${f(end - 0.08)};${f(end)};1`}
      />
    </g>
  );
}

const sourcePath = (i: number) => {
  const y = TILE_Y(i) + 20;
  return `M250 ${y} C 345 ${y}, 335 ${MID}, ${HUB.x} ${MID}`;
};
const OUT_PATH = `M${HUB.x + HUB.w} ${MID} L ${LIST_X} ${MID}`;

export function SourcesFlow() {
  const svg = useRef<SVGSVGElement>(null);
  const [paused, setPaused] = useState(false);

  const pause = (on: boolean) => {
    setPaused(on);
    if (on) svg.current?.pauseAnimations();
    else svg.current?.unpauseAnimations();
  };

  return (
    <div className="sf-wrap">
      <div
        className={paused ? "sf sf-paused" : "sf"}
        style={{ "--cycle": `${CYCLE}s` } as CSSProperties}
        onMouseEnter={() => pause(true)}
        onMouseLeave={() => pause(false)}
      >
        <svg ref={svg} className="sf-lines" viewBox="0 0 1000 320" aria-hidden="true">
          {SOURCES.map((s, i) => (
            <path key={s} d={sourcePath(i)} className="sf-path" />
          ))}
          <path d={OUT_PATH} className="sf-path" />
          {INCOMING.map((t, i) => (
            <Token key={t.initials} path={sourcePath(i)} at={departs(i)} travel={TRAVEL} {...t} />
          ))}
          {SHORTLIST.map((p, j) => (
            <Token key={p.initials} path={OUT_PATH} at={outDeparts(j)} travel={0.6} initials={p.initials} hue={p.hue} />
          ))}
        </svg>

        <ul className="sf-sources" aria-label="Sources">
          {SOURCES.map((s, i) => {
            const Logo = SOURCE_LOGOS[s];
            return (
              <li
                key={s}
                className="sf-source"
                style={
                  {
                    "--y": TILE_Y(i),
                    "--delay": `${departs(i) - 0.15}s`,
                  } as CSSProperties
                }
              >
                <span className="sf-logo">{Logo ? <Logo /> : null}</span>
                <span className="sf-name">{s}</span>
              </li>
            );
          })}
        </ul>

        <div className="sf-hub" style={{ "--x": HUB.x, "--y": HUB.y } as CSSProperties}>
          <span className="sf-mark">
            <span className="sf-ring" aria-hidden="true" />
            <MarkTile size={40} markSize={24} />
          </span>
          <span className="sf-count" aria-hidden="true" />
          <span className="sr-only">Parley scores each candidate against your plan</span>
        </div>

        <div className="sf-list">
          <div className="sf-head">
            <b>Shortlist</b>
            <span>Bar 80</span>
          </div>
          <ul aria-label="Sample shortlist">
            {SHORTLIST.map((p, r) => (
              <li key={p.name} className="sf-row" style={{ "--delay": `${ROW_AT(r)}s` } as CSSProperties}>
                <span
                  className="sf-av"
                  style={{
                    background: `hsl(${p.hue} 45% var(--av-l))`,
                    color: `hsl(${p.hue} 45% var(--av-t))`,
                  }}
                >
                  {p.initials}
                </span>
                <span className="sf-person">{p.name}</span>
                <span className="sf-bar">
                  <i style={{ width: `${p.fit}%` }} />
                </span>
                <span className="sf-fit">{p.fit}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
