/* The home page's "For any role you hire for": one role at a time. The sample search's title
   large on the left with what it's scored against and step dots for the eight roles; the
   shortlist on the right. It steps through the roles on its own, pauses while the pointer or
   focus is on it, and holds still under reduced motion. Every person and score is a sample. */

import type { ReactElement } from "react";

import { useAutoStep } from "./autoStep";
import { Gmail, LinkedIn, ParleyData, ProfilePdf, SalesNavigator } from "./SourceLogos";

interface Person {
    name: string;
    now: string;
    fit: number;
    hue: number;
}

/* Each role the band steps through: the sample search's title, what it's scored against and
   its shortlist. */
const ROLES: { role: string; title: string; criteria: string[]; people: Person[] }[] = [
    {
        role: "Software engineers",
        title: "Staff Backend Engineer",
        criteria: ["Go or Rust in production", "Owned a service at scale", "US time zones"],
        people: [
            { name: "Maya Okafor", now: "Senior Engineer, payments platform", fit: 92, hue: 42 },
            { name: "Tom Lindqvist", now: "Backend Lead, logistics", fit: 86, hue: 200 },
            { name: "Aisha Rahman", now: "Staff Engineer, fintech", fit: 81, hue: 150 },
        ],
    },
    {
        role: "Account executives",
        title: "Enterprise AE, SaaS",
        criteria: ["Closed $100k+ deals", "Sold to IT buyers", "Shows quota attainment"],
        people: [
            { name: "Jordan Tate", now: "Enterprise AE, security software", fit: 88, hue: 210 },
            { name: "Lucia Ferrer", now: "Senior AE, HR tech", fit: 84, hue: 12 },
            { name: "Sam Osei", now: "Mid-market AE, data tools", fit: 80, hue: 120 },
        ],
    },
    {
        role: "Nurses and clinic staff",
        title: "Registered Nurse, ICU",
        criteria: ["Active RN licence", "Two years in critical care", "Open to nights"],
        people: [
            { name: "Grace Mensah", now: "ICU nurse, teaching hospital", fit: 90, hue: 340 },
            { name: "Ravi Kumar", now: "Critical care RN", fit: 85, hue: 30 },
            { name: "Hannah Cole", now: "Step-down unit RN", fit: 82, hue: 260 },
        ],
    },
    {
        role: "Finance and accounting",
        title: "Senior Accountant, CPA",
        criteria: ["CPA", "Has led month-end close", "NetSuite"],
        people: [
            { name: "Daniel Reyes", now: "Accountant, manufacturing", fit: 85, hue: 16 },
            { name: "Mei Chen", now: "Senior Associate, audit", fit: 83, hue: 180 },
            { name: "Owen Burke", now: "Staff Accountant, SaaS", fit: 79, hue: 90 },
        ],
    },
    {
        role: "Operations managers",
        title: "Operations Manager",
        criteria: ["Ran more than one site", "Led teams of 20 or more", "Lean or Six Sigma"],
        people: [
            { name: "Priya Natarajan", now: "Ops Manager, distribution", fit: 87, hue: 232 },
            { name: "Marcus Hill", now: "Site Lead, fulfilment", fit: 83, hue: 24 },
            { name: "Elena Petrova", now: "Operations Supervisor, retail", fit: 80, hue: 300 },
        ],
    },
    {
        role: "Designers",
        title: "Senior Product Designer",
        criteria: ["Shipped B2B product", "Design systems work", "Portfolio shows outcomes"],
        people: [
            { name: "Lena Brooks", now: "Product Designer, analytics", fit: 91, hue: 280 },
            { name: "Kenji Mori", now: "Designer, developer tools", fit: 86, hue: 190 },
            { name: "Sofia Alves", now: "UX Designer, healthcare", fit: 82, hue: 40 },
        ],
    },
    {
        role: "Skilled trades",
        title: "Licensed Electrician",
        criteria: ["Journeyman licence", "Commercial work", "Within 30 miles"],
        people: [
            { name: "Luis Ortega", now: "Electrician, commercial builds", fit: 89, hue: 45 },
            { name: "Ben Walsh", now: "Journeyman, industrial", fit: 84, hue: 210 },
            { name: "Kofi Asante", now: "Electrician, light commercial", fit: 80, hue: 140 },
        ],
    },
    {
        role: "Executives",
        title: "VP Finance",
        criteria: ["Led a finance team of 10+", "Series B to D", "Has run a raise"],
        people: [
            { name: "Claire Dubois", now: "Finance Director, marketplace", fit: 84, hue: 330 },
            { name: "Nathan Price", now: "Head of FP&A, SaaS", fit: 81, hue: 220 },
            { name: "Amara Obi", now: "Controller, healthtech", fit: 78, hue: 20 },
        ],
    },
];

const SOURCES: { name: string; Logo: () => ReactElement }[] = [
    { name: "Gmail", Logo: Gmail },
    { name: "Our people data, 850M+ people", Logo: ParleyData },
    { name: "Recruiter exports", Logo: LinkedIn },
    { name: "Sales Navigator", Logo: SalesNavigator },
    { name: "Profile PDFs", Logo: ProfilePdf },
];

const STEP_MS = 3600;

const initials = (name: string) =>
    name
        .split(" ")
        .map((w) => w[0])
        .join("");

export function RolesBand() {
    const { at, setAt, held, holdProps } = useAutoStep(ROLES.length, STEP_MS);
    const role = ROLES[at] ?? ROLES[0];
    if (!role) return null;

    return (
        <div className="rb" {...holdProps}>
            <div className="rb-left">
                <span className="rb-kicker">Sample search</span>
                <div className="rb-in" key={role.role}>
                    <h3 className="rb-title">{role.title}</h3>
                    <ul className="rb-criteria" aria-label="Scored against">
                        {role.criteria.map((c) => (
                            <li key={c}>{c}</li>
                        ))}
                    </ul>
                </div>
                <div className="rb-dots" aria-label="Roles">
                    {ROLES.map((r, i) => (
                        <button
                            key={r.role}
                            type="button"
                            aria-label={r.role}
                            aria-pressed={i === at}
                            onClick={() => {
                                setAt(i);
                            }}
                            style={i === at ? { "--run": `${String(STEP_MS)}ms` } : undefined}
                        >
                            {i === at && !held ? <i key={at} /> : null}
                        </button>
                    ))}
                    <span>{role.role}</span>
                </div>
            </div>

            <div className="rb-right">
                <div className="rb-head">
                    <span>Shortlist</span>
                    <span>Fit</span>
                </div>
                <ol className="rb-people" key={role.role}>
                    {role.people.map((p, r) => (
                        <li key={p.name} style={{ "--d": `${String(120 + r * 110)}ms` }}>
                            <span className="rb-av" style={{ "--h": p.hue }} aria-hidden="true">
                                {initials(p.name)}
                            </span>
                            <span className="rb-who">
                                <b>{p.name}</b>
                                <small>{p.now}</small>
                            </span>
                            <span className="rb-bar" aria-hidden="true">
                                <i style={{ width: `${String(p.fit)}%` }} />
                            </span>
                            <span className="rb-fit">{p.fit}</span>
                        </li>
                    ))}
                </ol>
                <div className="rb-sources">
                    <span>Found through</span>
                    <ul aria-label="Sources">
                        {SOURCES.map(({ name, Logo }) => (
                            <li key={name}>
                                <span className="rb-logo">
                                    <Logo />
                                </span>
                                {name}
                            </li>
                        ))}
                    </ul>
                </div>
            </div>
        </div>
    );
}
