/* The explorer's copy of the app frame, built from the real Sidebar, TopBar, thread pieces and
   Composer with demo data. Sidebar links are caught and turned into explorer screens, so nothing
   here navigates away or calls the API. */

import { useState, type MouseEvent, type ReactNode } from "react";

import { FIXTURES, fakeAct } from "@/cards/fixtures";
import { CardView } from "@/cards/registry";
import type { CardOut } from "@/lib/api/conversation";
import type { SearchSummary } from "@/lib/api/endpoints";
import type { RouteName } from "@/lib/router";
import { ParleyMessage, RecruiterBubble } from "@/thread/Thread";
import { Composer } from "@/thread/Composer";
import { Sidebar } from "@/ui/Sidebar";

import { DEMO_SEARCHES, DEMO_USER } from "./demo";
import { useItem } from "./storeContext";

/** Any card, with actions that change a local copy. */
export function LocalCard({ card: initial }: { card: CardOut }) {
  const [card, setCard] = useState(initial);
  return (
    <CardView
      card={card}
      act={(verb, args = {}) => {
        const next = fakeAct(card, verb, args);
        setCard(next);
        return Promise.resolve(next);
      }}
    />
  );
}

/** A card from the fixtures, by its title in FIXTURES, with actions that change a local copy. */
export function Fx({ title, item }: { title: string; item?: string }) {
  const found = FIXTURES.find((f) => f.title === title);
  const [card, setCard] = useState<CardOut | null>(found?.card ?? null);
  const [, markItem] = useItem(item);
  if (!card) return <p className="text-[13px] text-bad">No fixture called "{title}".</p>;
  return (
    <CardView
      card={card}
      act={(verb, args = {}) => {
        const next = fakeAct(card, verb, args);
        setCard(next);
        if (DECISIONS.has(verb)) markItem();
        return Promise.resolve(next);
      }}
    />
  );
}

export function Say({
  speaker = "planner",
  time,
  text,
  children,
}: {
  speaker?: string;
  time?: string;
  text: string;
  children?: ReactNode;
}) {
  return (
    <ParleyMessage speaker={speaker} time={time} text={text} cards={[]}>
      {children}
    </ParleyMessage>
  );
}

export function Me({ text, time = "9:40 AM" }: { text: string; time?: string }) {
  return <RecruiterBubble name={DEMO_USER.name.split(" ")[0] ?? DEMO_USER.name} time={time} text={text} />;
}

/** The thread's centred column, as the app lays it out. */
export function Column({ children }: { children: ReactNode }) {
  return <div className="mx-auto w-full max-w-column px-5 pt-6 pb-10 max-md:px-4">{children}</div>;
}

export function ComposerBar({
  placeholder,
  chips = [],
  autonomy = "You approve every message before it sends",
}: {
  placeholder?: string;
  chips?: string[];
  autonomy?: string;
}) {
  const [value, setValue] = useState("");
  const [sent, setSent] = useState<string[]>([]);
  return (
    <div className="flex-none">
      {sent.length ? (
        <div className="mx-auto w-full max-w-column px-5">
          {sent.map((s, i) => (
            <Me key={i} text={s} time="Now" />
          ))}
        </div>
      ) : null}
      <div className="mx-auto w-full max-w-[760px] px-5 pb-4 max-md:px-3">
        <Composer
          value={value}
          onChange={setValue}
          onSubmit={(v) => {
            if (!v.trim()) return;
            setSent((s) => [...s, v.trim()]);
            setValue("");
          }}
          placeholder={placeholder}
          chips={chips}
          autonomy={autonomy}
        />
      </div>
    </div>
  );
}

/** Card actions that settle a waiting item. */
const DECISIONS = new Set([
  "approve",
  "skip",
  "discard",
  "send_answer",
  "take_over",
  "not_now",
  "mark_sent",
  "resolve",
]);

/** The app's sidebar and main area. `onGo` gets the path of a sidebar link the app would follow. */
export function AppFrame({
  current,
  onGo,
  children,
  searches = DEMO_SEARCHES,
}: {
  current: { name: RouteName; id?: string };
  onGo: (href: string) => void;
  children: ReactNode;
  searches?: SearchSummary[];
}) {
  const [collapsed, setCollapsed] = useState(false);
  function catchLinks(event: MouseEvent) {
    const anchor = event.target instanceof Element ? event.target.closest("a") : null;
    if (!anchor) return;
    event.preventDefault();
    const href = anchor.getAttribute("href") ?? "/";
    onGo(href);
  }
  return (
    <div
      className="grid h-full min-h-0 overflow-hidden bg-bg text-ink max-md:grid-cols-[minmax(0,1fr)]"
      style={{ gridTemplateColumns: collapsed ? "60px minmax(0,1fr)" : "232px minmax(0,1fr)" }}
    >
      <div className="min-h-0 max-md:hidden" onClickCapture={catchLinks}>
        <Sidebar
          current={current}
          collapsed={collapsed}
          onToggle={() => setCollapsed((c) => !c)}
          searches={searches}
          searchesStatus="ready"
          needs={searches.reduce((n, s) => n + s.needs, 0)}
          user={DEMO_USER}
          onSignOut={() => undefined}
        />
      </div>
      <main className="relative flex min-h-0 min-w-0 flex-col overflow-hidden bg-bg">{children}</main>
    </div>
  );
}
