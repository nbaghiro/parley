/* The card registry: one component per card type, keyed on `type`. A type this version doesn't
   know renders as a link. */

import { useContext, type ComponentType } from "react";

import { cardKey } from "@/lib/api/conversation";
import { useCard, type CardStore } from "@/lib/cards";
import { describeError } from "@/lib/api/http";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";

import { afterAct } from "./afterAct";
import { DraftCard } from "./DraftCard";
import { FileCard } from "./FileCard";
import { NeedsCard } from "./NeedsCard";
import { PeopleCard } from "./PeopleCard";
import { PersonCard } from "./PersonCard";
import { PlanCard } from "./PlanCard";
import { ConnectionCard } from "./ConnectionCard";
import { ProposalCard } from "./ProposalCard";
import { ReplyCard } from "./ReplyCard";
import { StatsCard } from "./StatsCard";
import { UnknownCard } from "./UnknownCard";
import { CardEventsContext, type CardProps } from "./types";

const REGISTRY: Record<string, ComponentType<CardProps>> = {
  plan: PlanCard,
  proposal: ProposalCard,
  connection: ConnectionCard,
  file: FileCard,
  people: PeopleCard,
  person: PersonCard,
  draft: DraftCard,
  reply: ReplyCard,
  needs: NeedsCard,
  stats: StatsCard,
};

/** The API knows the card's type but can't build it yet (lib/cards.ts). */
function isUnsupported(data: unknown): boolean {
  return typeof data === "object" && data !== null && (data as { unsupported?: unknown }).unsupported === true;
}

/** A card from its data, through the registry. */
export function CardView(props: CardProps) {
  const Component = REGISTRY[props.card.type];
  if (!Component || isUnsupported(props.card.data)) return <UnknownCard card={props.card} />;
  return <Component {...props} />;
}

/** A card in the thread by its ref: loads its data, shows loading and failure, and runs its
    actions through POST /api/act. */
export function ThreadCard({ type, cardRef, store }: { type: string; cardRef: string; store?: CardStore }) {
  const { state, retry, act } = useCard(cardKey(type, cardRef), store);
  const events = useContext(CardEventsContext);

  if (state.status === "loading") {
    return (
      <Card label="Loading a card" aria-busy="true" data-card-loading={type}>
        <div className="px-4 py-3.5">
          <div className="h-2.5 w-[42%] animate-pulse rounded-[5px] bg-soft2" />
          <div className="mt-3 h-2.5 w-[84%] animate-pulse rounded-[5px] bg-soft2" />
          <div className="mt-2 h-2.5 w-[64%] animate-pulse rounded-[5px] bg-soft2" />
        </div>
      </Card>
    );
  }
  if (state.status === "missing") {
    return (
      <Card label="Card unavailable">
        <p className="m-0 px-4 py-3 text-[13.5px] text-mute">{state.message ?? "This card is no longer available."}</p>
      </Card>
    );
  }
  if (state.status === "failed") {
    return (
      <Card label="Card failed to load">
        <div className="flex items-center gap-3 px-4 py-3">
          <p role="alert" className="m-0 flex-1 text-[13.5px] text-mute">
            {describeError(state.error, "This card couldn't be loaded.")}
          </p>
          <Button size="sm" onClick={retry}>
            Try again
          </Button>
        </div>
      </Card>
    );
  }
  return (
    <CardView
      card={state.card}
      act={async (verb, args) => {
        const card = await act(verb, args);
        afterAct(card, store);
        events.onActed?.(card, verb);
        return card;
      }}
    />
  );
}
