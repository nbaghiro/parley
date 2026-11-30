/* The home page's "For any role you hire for" section. A quiet row of roles, each with a sample
   fit score, drifts past to show the same scoring works for each; below, SourcesFlow animates
   where candidates come from and the shortlist Parley returns. The motion pauses on hover and
   stops under reduced motion. Every person and score here is a sample. */

import type { CSSProperties } from "react";

import { SourcesFlow } from "@/screens/marketing/SourcesFlow";

import "./roles.css";

/* A line icon for each kind of role, drawn on the same 24px grid as the app's icons. */
const ICONS = {
  code: '<path d="m8 8-4 4 4 4M16 8l4 4-4 4M13.5 5l-3 14"/>',
  trend: '<path d="m3 17 6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
  pulse: '<path d="M3 12h4l2.5-5 5 10 2.5-5h4"/>',
  calc: '<rect x="5" y="3" width="14" height="18" rx="2.5"/><path d="M8.5 7.5h7M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 16h.01M12 16h.01M15.5 16h.01"/>',
  clip: '<rect x="5" y="4.5" width="14" height="16.5" rx="2.5"/><path d="M9 4.5V3h6v1.5M9 13l2 2 4-4"/>',
  pen: '<path d="m12 19 7-7 3 3-7 7-3-3z"/><path d="m18 13-1.5-7.5L2 2l3.5 14.5L13 18l5-5z"/><path d="m2 2 7.6 7.6"/><circle cx="11" cy="11" r="2"/>',
  wrench:
    '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.8-3.8a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9l-3.8 3.8z"/>',
  brief:
    '<rect x="3" y="7" width="18" height="13" rx="2.5"/><path d="M9 7V5.5A2.5 2.5 0 0 1 11.5 3h1A2.5 2.5 0 0 1 15 5.5V7M3 13h18M11 13v2h2v-2"/>',
};

type RoleCard = {
  role: string;
  title: string;
  icon: keyof typeof ICONS;
  hue: number;
  fit: number;
};

const ROLES: RoleCard[] = [
  {
    role: "Software engineers",
    title: "Staff Backend Engineer",
    icon: "code",
    hue: 250,
    fit: 92,
  },
  {
    role: "Account executives",
    title: "Enterprise AE, SaaS",
    icon: "trend",
    hue: 200,
    fit: 88,
  },
  {
    role: "Nurses and clinic staff",
    title: "Registered Nurse, ICU",
    icon: "pulse",
    hue: 350,
    fit: 90,
  },
  {
    role: "Finance and accounting",
    title: "Senior Accountant, CPA",
    icon: "calc",
    hue: 150,
    fit: 85,
  },
  {
    role: "Operations managers",
    title: "Operations Manager",
    icon: "clip",
    hue: 30,
    fit: 87,
  },
  {
    role: "Designers",
    title: "Senior Product Designer",
    icon: "pen",
    hue: 280,
    fit: 91,
  },
  {
    role: "Skilled trades",
    title: "Licensed Electrician",
    icon: "wrench",
    hue: 45,
    fit: 89,
  },
  {
    role: "Executives",
    title: "VP Finance",
    icon: "brief",
    hue: 330,
    fit: 84,
  },
];

function RoleIcon({ icon, hue }: { icon: RoleCard["icon"]; hue: number }) {
  return (
    <span className="rs-ico" style={{ "--h": hue } as CSSProperties} aria-hidden="true">
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
        dangerouslySetInnerHTML={{ __html: ICONS[icon] }}
      />
    </span>
  );
}

function Card({ card }: { card: RoleCard }) {
  return (
    <li className="rs-card" title={`Sample: ${card.title}, fit ${card.fit}`}>
      <RoleIcon icon={card.icon} hue={card.hue} />
      <span className="rs-role">{card.role}</span>
      <span className="rs-num">{card.fit}</span>
    </li>
  );
}

/* The strip. The list is drawn twice so the loop has no seam; the copy is hidden from assistive
   technology, which reads each role once. */
function Strip({ cards }: { cards: RoleCard[] }) {
  return (
    <div className="rs-strip" aria-label="Roles">
      <div className="rs-track">
        <ul className="rs-list">
          {cards.map((c) => (
            <Card key={c.role} card={c} />
          ))}
        </ul>
        <ul className="rs-list" aria-hidden="true">
          {cards.map((c) => (
            <Card key={c.role} card={c} />
          ))}
        </ul>
      </div>
    </div>
  );
}

export function RolesAndSources() {
  return (
    <section aria-labelledby="roles-title" className="pb-24">
      <div className="mx-auto max-w-[1180px] px-4 text-center sm:px-6">
        <h2
          id="roles-title"
          className="m-0 mb-3 font-prose text-[28px] leading-[1.15] font-normal tracking-[-0.015em] sm:text-[34px]"
        >
          For any role you hire for
        </h2>
        <p className="mx-auto mb-10 max-w-[560px] text-[16px] leading-[1.6] text-mute">
          Parley scores people against the criteria you agree on, so the same flow works for a sales hire, a clinic role
          or an engineering team.
        </p>
      </div>

      <Strip cards={ROLES} />

      <div className="mx-auto mt-16 max-w-[1080px] px-4 sm:px-6">
        <p className="m-0 mb-6 text-center text-[13px] text-faint">Works with what you already use</p>
        <SourcesFlow />
        <p className="m-0 mt-5 text-center text-[12.5px] text-faint">People and scores shown here are samples.</p>
      </div>
    </section>
  );
}
