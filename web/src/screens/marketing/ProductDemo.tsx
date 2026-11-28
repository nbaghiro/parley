/* The marketing page's product demo: a recruiter hands Parley a job description, Parley proposes
   a plan, scores three people and drafts an intro that waits for approval. It loops like a muted
   video with a pause button, and the chapters below it follow along. Sample people only. */

import { useState } from "react";

import { Mark } from "@/ui/Mark";

import "./demo.css";

const PEOPLE = [
  { initials: "MO", name: "Maya Okafor", role: "Staff Engineer, Payments · Toronto", fit: 92, hue: 42, row: "pd-r1" },
  { initials: "DR", name: "Daniel Reyes", role: "Senior Backend Engineer · Remote", fit: 87, hue: 16, row: "pd-r2" },
  { initials: "PN", name: "Priya Natarajan", role: "Backend Lead, Fintech · Vancouver", fit: 81, hue: 232, row: "pd-r3" },
];

const CHAPTERS = [
  {
    label: "01 · Plan",
    title: "Start from the job description",
    body: "Parley replies with the titles, skills and locations it will search and how it will score people. You edit the plan before anything runs.",
  },
  {
    label: "02 · Review",
    title: "See who clears your bar",
    body: "Each candidate comes with a fit score and the reasons behind it. You approve the people worth contacting.",
  },
  {
    label: "03 · Approve",
    title: "Approve every message",
    body: "Drafts go out from your Gmail only after you approve them, and replies come back into the same conversation.",
  },
];

function Tile() {
  return (
    <span className="pd-tile">
      <Mark fg="var(--pri-ink)" hl="var(--pri)" />
    </span>
  );
}

function Who({ role, time }: { role: string; time: string }) {
  return (
    <div className="pd-who">
      <Tile />
      <b>Parley</b>
      <span className="pd-role">{role}</span>
      <span className="pd-time pd-mono">{time}</span>
    </div>
  );
}

export function ProductDemo() {
  const [paused, setPaused] = useState(false);

  return (
    <div className={paused ? "pd-wrap pd-paused" : "pd-wrap"}>
      <div className="rounded-[18px] border border-line bg-soft p-2 sm:p-3.5">
        <div className="relative shadow-[0_1px_2px_rgba(0,0,0,.04),0_30px_70px_-40px_rgba(0,0,0,.28)]">
          <div
            className="pd"
            role="img"
            aria-label="Product demo: a recruiter pastes a job description, Parley proposes a search plan, scores three candidates and drafts an intro email that waits for approval."
          >
            <div className="pd-side" aria-hidden="true">
              <div className="pd-brand">
                <Tile />
                Parley
              </div>
              <div className="pd-new">
                <span>New search</span>
                <span className="pd-mono">N</span>
              </div>
              <div className="pd-nav on">Today</div>
              <div className="pd-nav">
                <span>Needs you</span>
                <span className="pd-badge">1</span>
              </div>
              <div className="pd-label">Searches</div>
              <div className="pd-nav">
                <span>Backend, Payments</span>
                <span className="pd-mono">3</span>
              </div>
              <div className="pd-nav">
                <span>Staff Designer</span>
                <span className="pd-mono">12</span>
              </div>
              <div className="pd-nav">
                <span>Data Engineer</span>
                <span className="pd-mono">7</span>
              </div>
            </div>

            <div className="pd-main" aria-hidden="true">
              <div className="pd-top">
                <span className="pd-chip">Senior Backend Engineer, Payments</span>
                <span className="pd-pill">Every message approved</span>
              </div>
              <div className="pd-thread">
                <div className="pd-col">
                  <div className="pd-item pd-u">
                    <div className="pd-in pd-me">
                      <div className="pd-bubble">
                        Here's the description for a senior backend engineer on payments. Toronto or remote.
                      </div>
                      <span className="pd-file">payments-backend.pdf · 2 pages</span>
                    </div>
                  </div>
                  <div className="pd-item pd-st">
                    <div className="pd-in pd-status">
                      <span className="pd-dot" />
                      Reading the description
                    </div>
                  </div>
                  <div className="pd-item pd-p1">
                    <div className="pd-in">
                      <Who role="Planner" time="9:41" />
                      <p className="pd-prose">Here's the plan. Change anything before I start.</p>
                      <div className="pd-card">
                        <div className="pd-card-h">
                          <b>Search plan</b>
                          <span>Bar 80</span>
                        </div>
                        <div className="pd-row">
                          <span className="pd-k">Titles</span>
                          <span>Senior or Staff Backend Engineer</span>
                        </div>
                        <div className="pd-row">
                          <span className="pd-k">Must have</span>
                          <span>Payments or ledgers, Go or Java, 6+ years</span>
                        </div>
                        <div className="pd-row">
                          <span className="pd-k">Where</span>
                          <span>Toronto, or remote in Canada</span>
                        </div>
                        <div className="pd-foot">
                          <span className="pd-btn">Edit</span>
                          <span className="pd-btn p pd-press-a">Start search</span>
                        </div>
                      </div>
                    </div>
                  </div>
                  <div className="pd-item pd-p2">
                    <div className="pd-in">
                      <Who role="Sourcer" time="9:58" />
                      <p className="pd-prose">I scored 38 people. These three clear your bar.</p>
                      <div className="pd-card">
                        {PEOPLE.map((p) => (
                          <div key={p.name} className={`pd-person ${p.row}`}>
                            <span
                              className="pd-av"
                              style={{
                                background: `hsl(${p.hue} 45% var(--av-l))`,
                                color: `hsl(${p.hue} 45% var(--av-t))`,
                              }}
                            >
                              {p.initials}
                            </span>
                            <span>
                              <b>{p.name}</b>
                              <small>{p.role}</small>
                            </span>
                            <span className="pd-fit">
                              <span className="pd-bar">
                                <i style={{ width: `${p.fit}%` }} />
                              </span>
                              {p.fit}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                  <div className="pd-item pd-p3">
                    <div className="pd-in">
                      <div className="pd-need">
                        <b>Needs you</b>
                        <span>Maya's intro email is ready.</span>
                      </div>
                      <div className="pd-card">
                        <div className="pd-card-h">
                          <b>To Maya Okafor</b>
                          <span>From your Gmail</span>
                        </div>
                        <p className="pd-draft">
                          Hi Maya, your work on the ledger migration at Northwind is close to what this team is building
                          next…
                        </p>
                        <div className="pd-foot">
                          <span className="pd-btn">Edit</span>
                          <span className="pd-btn p pd-press-b">Approve and send</span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
              <div className="pd-comp">
                <span>Message Parley</span>
                <span className="pd-send">
                  <svg viewBox="0 0 24 24" fill="none" stroke="var(--pri-ink)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 19V5M5 12l7-7 7 7" />
                  </svg>
                </span>
              </div>
            </div>
          </div>
          <div className="pd-ctrl">
            <button type="button" className="pd-play" aria-label={paused ? "Play demo" : "Pause demo"} onClick={() => setPaused((p) => !p)}>
              {paused ? (
                <svg viewBox="0 0 24 24" fill="#fff" aria-hidden="true">
                  <path d="M7 4.5v15l12-7.5z" />
                </svg>
              ) : (
                <svg viewBox="0 0 24 24" fill="#fff" aria-hidden="true">
                  <path d="M6 4h4v16H6zM14 4h4v16h-4z" />
                </svg>
              )}
            </button>
          </div>
        </div>
      </div>

      <ol className="pd-chapters" aria-label="What the demo shows">
        {CHAPTERS.map((c, i) => (
          <li key={c.label}>
            <div className="pd-ch-line">
              <span className={`pd-ch-fill pd-ch-f${i + 1}`} />
            </div>
            <div className={`pd-ch-t pd-ch-t${i + 1}`}>
              <p className="m-0 mb-1.5 font-mono text-[12px] text-mute">{c.label}</p>
              <h3 className="m-0 mb-1.5 text-[16px] font-semibold">{c.title}</h3>
              <p className="m-0 text-[14.5px] leading-[1.6] text-mute">{c.body}</p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}
