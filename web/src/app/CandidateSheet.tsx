/* The candidate sheet over any signed-in page (plan 3.3): `?candidate=<id>` in the URL opens it
   with that person's card, loaded and acted on through the same card store as the thread, so an
   approval here updates the people card behind it at once. Under the details sit the drafts
   waiting for this person and what has been sent (CandidateMessages, M4). */

import { CandidateMessages } from "@/app/CandidateMessages";
import { PersonCard } from "@/cards/PersonCard";
import { personKey, toPersonData } from "@/cards/people";
import { afterAct } from "@/cards/afterAct";
import { CardPlacementContext } from "@/cards/types";
import { candidateIn, closeCandidate } from "@/lib/candidate";
import { describeError } from "@/lib/api/http";
import { useCard } from "@/lib/cards";
import { useLocation } from "@/lib/router";
import { Button, IconButton } from "@/ui/Button";
import { Icon } from "@/ui/Icon";
import { Sheet } from "@/ui/Sheet";

export function CandidateSheet() {
  const { search } = useLocation();
  const id = candidateIn(search);
  if (!id) return null;
  return (
    <Sheet title="Candidate" onClose={closeCandidate}>
      <SheetBody key={id} id={id} />
    </Sheet>
  );
}

/** A person card the API couldn't build yet comes back with no fields (lib/cards.ts). */
function hasData(data: unknown): boolean {
  return !!data && typeof data === "object" && Object.keys(data).length > 0;
}

function SheetBody({ id }: { id: string }) {
  const { state, retry, act } = useCard(personKey(id));

  if (state.status === "ready" && state.card.type === "person" && hasData(state.card.data)) {
    return (
      <CardPlacementContext.Provider
        value={{
          place: "sheet",
          onClose: closeCandidate,
          extra: <CandidateMessages candidateId={id} name={toPersonData(state.card.data, state.card.ref).name} />,
        }}
      >
        <PersonCard
          card={state.card}
          act={async (verb, args) => {
            const card = await act(verb, args);
            afterAct(card);
            return card;
          }}
        />
      </CardPlacementContext.Provider>
    );
  }

  return (
    <>
      <div className="flex items-center justify-between border-b border-line px-6 py-4 max-sm:px-4">
        <span className="text-[15px] font-semibold">Candidate</span>
        <IconButton label="Close candidate" onClick={closeCandidate}>
          <Icon name="x" size={16} />
        </IconButton>
      </div>
      <div className="px-6 py-6 max-sm:px-4">
        {state.status === "loading" ? (
          <div aria-busy="true">
            <p className="m-0 mb-4 text-[13px] text-faint">Loading this person.</p>
            <div className="h-2.5 w-[46%] animate-pulse rounded-[5px] bg-soft2" />
            <div className="mt-3 h-2.5 w-[82%] animate-pulse rounded-[5px] bg-soft2" />
            <div className="mt-3 h-2.5 w-[68%] animate-pulse rounded-[5px] bg-soft2" />
          </div>
        ) : state.status === "failed" ? (
          <div className="flex flex-col items-start gap-3">
            <p role="alert" className="m-0 text-[14px] text-mute">
              {describeError(state.error, "This person couldn't be loaded.")}
            </p>
            <Button size="sm" onClick={retry}>
              Try again
            </Button>
          </div>
        ) : (
          <div className="flex flex-col items-start gap-3">
            <p className="m-0 text-[14px] text-mute">
              {state.status === "ready"
                ? "Candidate details can't be shown here yet."
                : state.status === "missing" && state.message
                ? state.message
                : "This person couldn't be found. They may have been removed, or they belong to another account."}
            </p>
            <Button size="sm" onClick={closeCandidate}>
              Close
            </Button>
          </div>
        )}
      </div>
    </>
  );
}
