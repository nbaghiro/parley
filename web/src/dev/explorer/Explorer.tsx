/* /dev/explorer: the whole app as a playground, for nailing down designs before they're built.
   Each screen is a real surface (sidebar, top bar, thread, composer, cards) with demo content, and
   some have variants that lay out the same facts differently. The screen, variant and theme live
   in the address so a view can be shared. Development only; nothing here calls the API. */

import { useMemo, useState, type ReactNode } from "react";

import { fixturePerson } from "@/cards/fixtures";
import { CardEventsContext, CardPlacementContext, type CardEvents } from "@/cards/types";
import type { CardOut } from "@/lib/api/conversation";
import { navigate, useLocation, type RouteName } from "@/lib/router";
import { cx } from "@/ui/cx";
import { Sheet } from "@/ui/Sheet";

import { AppFrame, LocalCard } from "./frame";
import { FullApp } from "./FullApp";
import { NewArtifacts, SearchCards, SearchLedger, TodayCurrent, TodayDigest } from "./screens";

type Variant = { key: string; name: string; note: string; status: "built" | "proposal"; View: () => ReactNode };
type Screen = {
  key: string;
  name: string;
  route: { name: RouteName; id?: string };
  variants: Variant[];
  /** Draws its own app frame and navigation (the full app). */
  ownFrame?: boolean;
};

const SCREENS: Screen[] = [
  {
    key: "app",
    name: "Full app",
    route: { name: "today" },
    ownFrame: true,
    variants: [
      {
        key: "recommended",
        name: "Recommended",
        status: "proposal",
        note: "Every surface with the recommended setup. Use the sidebar: Today is the digest, Needs you is a queue, searches show a ledger and live runs, New search starts from one question. Approving anywhere updates every count.",
        View: FullApp,
      },
    ],
  },
  {
    key: "today",
    name: "Today",
    route: { name: "today" },
    variants: [
      {
        key: "current",
        name: "Current",
        status: "built",
        note: "Today as built: the greeting and summary, the prompt, then the Needs you and stats cards.",
        View: TodayCurrent,
      },
      {
        key: "digest",
        name: "Digest",
        status: "proposal",
        note: "The morning brief as one composed card sorted by what you do with it: decide, consider, know. Every decision is one tap.",
        View: TodayDigest,
      },
    ],
  },
  {
    key: "search",
    name: "Search conversation",
    route: { name: "search", id: "backend" },
    variants: [
      {
        key: "cards",
        name: "Cards",
        status: "built",
        note: "A search as built: each turn is one line in Parley's voice and one card. Background work shows up only when it lands.",
        View: SearchCards,
      },
      {
        key: "ledger",
        name: "Ledger",
        status: "proposal",
        note: "Overnight work as a quiet timeline of one-line steps with the role on the right. Only steps that need a decision open into a card; others expand for detail. A live Run card shows work in progress.",
        View: SearchLedger,
      },
    ],
  },
  {
    key: "artifacts",
    name: "New artifacts",
    route: { name: "search", id: "designer" },
    variants: [
      {
        key: "thread",
        name: "In a conversation",
        status: "proposal",
        note: "Five proposed cards where they'd appear: Quick choice, Compare, Sequence, Proposal, and Done with undo. Built on the app's Card and Button.",
        View: NewArtifacts,
      },
    ],
  },
];

function useView() {
  const { search } = useLocation();
  const screen = SCREENS.find((s) => s.key === search.get("screen")) ?? SCREENS[0]!;
  const variant = screen.variants.find((v) => v.key === search.get("v")) ?? screen.variants[0]!;
  const theme: "light" | "dark" = search.get("theme") === "dark" ? "dark" : "light";
  const go = (next: { screen?: string; v?: string; theme?: string; at?: string }) => {
    const params = new URLSearchParams(search);
    for (const [k, val] of Object.entries(next)) {
      if (val) params.set(k, val);
      else params.delete(k);
    }
    navigate(`/dev/explorer?${params.toString()}`, { replace: true });
  };
  return { screen, variant, theme, go };
}

function Seg<T extends string>({
  items,
  value,
  onPick,
}: {
  items: { key: T; name: string }[];
  value: T;
  onPick: (k: T) => void;
}) {
  return (
    <div className="flex flex-wrap gap-1 rounded-full border border-line2 bg-card p-1">
      {items.map((i) => (
        <button
          key={i.key}
          type="button"
          aria-pressed={i.key === value}
          onClick={() => onPick(i.key)}
          className={cx(
            "cursor-pointer rounded-full border-0 px-3 py-1 text-[12.5px] font-medium",
            i.key === value ? "bg-pri text-pri-ink" : "bg-transparent text-mute hover:bg-soft2 hover:text-ink",
          )}
        >
          {i.name}
        </button>
      ))}
    </div>
  );
}

export function Explorer() {
  const { screen, variant, theme, go } = useView();
  const [sheet, setSheet] = useState<CardOut | null>(null);
  const events = useMemo<CardEvents>(() => ({ onOpenCandidate: (id) => setSheet(fixturePerson(id)) }), []);
  const View = variant.View;

  return (
    <div data-theme="light" className="flex h-screen flex-col bg-side font-ui text-ink">
      <header className="flex flex-none flex-wrap items-center gap-3 border-b border-line bg-bg px-4 py-2.5">
        <b className="text-[14px] font-semibold">Explorer</b>
        <Seg
          items={SCREENS.map((s) => ({ key: s.key, name: s.name }))}
          value={screen.key}
          onPick={(k) => go({ screen: k, v: "", at: "" })}
        />
        {screen.variants.length > 1 ? (
          <Seg
            items={screen.variants.map((v) => ({ key: v.key, name: v.name }))}
            value={variant.key}
            onPick={(k) => go({ v: k })}
          />
        ) : null}
        <div className="ml-auto">
          <Seg
            items={[
              { key: "light", name: "Light" },
              { key: "dark", name: "Dark" },
            ]}
            value={theme}
            onPick={(k) => go({ theme: k === "light" ? "" : k })}
          />
        </div>
        <p className="m-0 flex w-full items-center gap-2 text-[13px] text-mute">
          <span
            className={cx(
              "rounded-full border px-2 py-px text-[11.5px] font-medium",
              variant.status === "built" ? "border-line2 text-mute" : "border-hl-line bg-hl text-hl-ink",
            )}
          >
            {variant.status === "built" ? "Built" : "Proposal"}
          </span>
          {variant.note}
        </p>
      </header>
      <div data-theme={theme} className="min-h-0 flex-1">
        <CardEventsContext.Provider value={events}>
          {screen.ownFrame ? (
            <View />
          ) : (
            <AppFrame
              key={`${screen.key}-${variant.key}`}
              current={screen.route}
              onGo={(href) => go({ screen: href.startsWith("/searches/") ? "search" : "today", v: "" })}
            >
              <View />
            </AppFrame>
          )}
          {sheet ? (
            <Sheet title="Candidate" onClose={() => setSheet(null)}>
              <CardPlacementContext.Provider value={{ place: "sheet", onClose: () => setSheet(null) }}>
                <LocalCard key={sheet.key} card={sheet} />
              </CardPlacementContext.Provider>
            </Sheet>
          ) : null}
        </CardEventsContext.Provider>
      </div>
    </div>
  );
}
