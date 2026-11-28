/* /dev/cards (plan 3.3): every card from fixtures, in the light and dark themes side by side.
   Actions run against a local copy, so edits, Start, approve and skip can be tried without the
   API. A name on the people card opens the candidate sheet with a fixture person. */

import { useMemo, useState } from "react";

import { FIXTURES, fakeAct, fixturePerson } from "@/cards/fixtures";
import { CardView } from "@/cards/registry";
import { CardEventsContext, CardPlacementContext, type CardEvents } from "@/cards/types";
import type { CardOut } from "@/lib/api/conversation";
import { Sheet } from "@/ui/Sheet";
import { TopBar } from "@/ui/TopBar";

function Fixture({ card: initial }: { card: CardOut }) {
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

export function CardsGallery() {
  // A name on the people card opens a local sheet with a fixture person, not the URL's sheet.
  const [sheet, setSheet] = useState<CardOut | null>(null);
  const events = useMemo<CardEvents>(() => ({ onOpenCandidate: (id) => setSheet(fixturePerson(id)) }), []);
  return (
    <CardEventsContext.Provider value={events}>
      <TopBar parts={["Cards", "Development"]} />
      <div className="flex-1 overflow-auto">
        <div className="mx-auto max-w-[1520px] px-6 pt-6 pb-24 max-md:px-4">
          <h1 className="m-0 mb-1 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">Cards</h1>
          <p className="mt-0 mb-6 max-w-[64ch] text-[14px] text-mute">
            Every card type from fixtures, in both themes. Actions here change a local copy only.
          </p>
          {FIXTURES.map((f) => (
            <section key={f.title} aria-label={f.title} className="mb-10">
              <h2 className="m-0 text-[15px] font-semibold">{f.title}</h2>
              <p className="mt-0.5 mb-2 text-[13px] text-mute">{f.note}</p>
              <div className="grid grid-cols-2 gap-4 max-xl:grid-cols-1">
                {(["light", "dark"] as const).map((theme) => (
                  <div key={theme} data-theme={theme} aria-label={`${f.title}, ${theme}`} role="group" className="rounded-2xl bg-bg px-5 pt-2 pb-5 text-ink ring-1 ring-line">
                    <div className="pt-2 font-mono text-[11px] text-faint">{theme}</div>
                    <div className="max-w-column">
                      <Fixture card={f.card} />
                    </div>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      </div>
      {sheet ? (
        <Sheet title="Candidate" onClose={() => setSheet(null)}>
          <CardPlacementContext.Provider value={{ place: "sheet", onClose: () => setSheet(null) }}>
            <Fixture key={sheet.key} card={sheet} />
          </CardPlacementContext.Provider>
        </Sheet>
      ) : null}
    </CardEventsContext.Provider>
  );
}
