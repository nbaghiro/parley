/* The card registry (plan 5): one component per card type, keyed on `type`. Types that arrive in
   later milestones (needs, stats) render as a link until their component is added here. */

import { useContext, type ComponentType } from "react";

import { cardKey } from "@/lib/api/conversation";
import { useCard, type CardStore } from "@/lib/cards";
import { describeError } from "@/lib/api/http";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

import { afterAct } from "./afterAct";
import { DraftCard } from "./DraftCard";
import { FileCard } from "./FileCard";
import { NoticeCard } from "./NoticeCard";
import { PeopleCard } from "./PeopleCard";
import { PersonCard } from "./PersonCard";
import { PlanCard } from "./PlanCard";
import { ReplyCard } from "./ReplyCard";
import { CardEventsContext, type CardProps } from "./types";
import { unknownCardHref } from "./shapes";

const REGISTRY: Record<string, ComponentType<CardProps>> = {
  plan: PlanCard,
  notice: NoticeCard,
  file: FileCard,
  people: PeopleCard,
  person: PersonCard,
  draft: DraftCard,
  reply: ReplyCard,
};

const TYPE_NAMES: Record<string, string> = {
  needs: "Needs you",
  stats: "Pipeline",
};

export function UnknownCard({ card }: Pick<CardProps, "card">) {
  const name = TYPE_NAMES[card.type] ?? card.type ?? "Card";
  const href = unknownCardHref(card.ref);
  return (
    <Card label={name} data-card="unknown">
      <div className="flex items-center gap-2 px-4 py-3 text-[13.5px] text-mute">
        <Icon name="layers" size={15} />
        {href ? (
          <Link to={href} className="font-medium text-acc underline underline-offset-[3px]">
            {name}
          </Link>
        ) : (
          <span className="font-medium text-ink">{name}</span>
        )}
        <span>This card can't be shown here yet.</span>
      </div>
    </Card>
  );
}

/** A card from its data, through the registry. */
export function CardView(props: CardProps) {
  const Component = REGISTRY[props.card.type];
  if (!Component) return <UnknownCard card={props.card} />;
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
