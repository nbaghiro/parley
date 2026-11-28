/* A static preview of a conversation, for the marketing page and the sign-in panel. */

import { Avatar } from "@/ui/Avatar";
import { FitScore } from "@/ui/FitScore";
import { MarkTile } from "@/ui/Mark";

const PEOPLE = [
  { name: "Maya Okafor", role: "Staff Engineer, Payments · Toronto", fit: 92 },
  { name: "Daniel Reyes", role: "Senior Backend Engineer · Remote", fit: 87 },
  { name: "Priya Natarajan", role: "Backend Lead, Fintech · Vancouver", fit: 81 },
];

/* Decorative: built from the same pieces as the thread, with sample people. */
export function Preview() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-3 select-none">
      <div className="rounded-[14px] border border-line bg-card p-4 shadow-[var(--pop)]">
        <div className="mb-2 flex items-center gap-2 text-[12.5px]">
          <MarkTile size={20} markSize={12} />
          <b className="font-semibold">Parley</b>
          <span className="text-faint">Sourcer</span>
          <span className="ml-auto font-mono text-[11.5px] text-faint">7:02</span>
        </div>
        <p className="m-0 mb-3 font-prose text-[15.5px] leading-[1.55]">
          I scored 38 new people overnight. These three clear your bar for Senior Backend Engineer, Payments.
        </p>
        <div className="overflow-hidden rounded-[10px] border border-line">
          {PEOPLE.map((p, i) => (
            <div
              key={p.name}
              className={`grid grid-cols-[30px_minmax(0,1fr)_auto] items-center gap-3 px-3 py-2.5 ${i ? "border-t border-line" : ""}`}
            >
              <Avatar name={p.name} />
              <div className="min-w-0">
                <b className="block text-[13px] font-medium">{p.name}</b>
                <small className="block truncate text-[12px] text-mute">{p.role}</small>
              </div>
              <FitScore score={p.fit} />
            </div>
          ))}
        </div>
      </div>
      <div className="ml-8 flex items-center gap-3 rounded-[14px] border border-hl-line bg-hl px-4 py-3 shadow-[var(--comp)]">
        <b className="text-[12.5px] font-semibold text-hl-ink">Needs you</b>
        <span className="min-w-0 flex-1 truncate text-[13px] text-hl-ink">Maya's intro email is ready.</span>
        <span className="rounded-[8px] bg-pri px-2.5 py-1 text-[12px] font-medium text-pri-ink">Review</span>
      </div>
    </div>
  );
}
