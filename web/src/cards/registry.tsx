/* The card registry: one component per card type, keyed on `type`. A type the API can't build yet,
   or one this bundle doesn't know (a tab left open across a deploy), renders as a link. */

import { useContext, useEffect } from "react";

import { cardKey } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { useCard, type CardStore } from "@/lib/cards";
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
import { ResumeCard } from "./ResumeCard";
import { StatsCard } from "./StatsCard";
import { UnknownCard } from "./UnknownCard";
import { CardEventsContext, type CardProps } from "./types";

/** A card from its data, by its type. */
export function CardView({ card, act }: CardProps) {
    const { type, ref } = card;
    switch (card.type) {
        case "plan":
            return <PlanCard card={card} act={act} />;
        case "proposal":
            return <ProposalCard card={card} act={act} />;
        case "resume":
            return <ResumeCard card={card} act={act} />;
        case "connection":
            return <ConnectionCard card={card} act={act} />;
        case "file":
            return <FileCard card={card} act={act} />;
        case "people":
            return <PeopleCard card={card} act={act} />;
        case "person":
            return <PersonCard card={card} act={act} />;
        case "draft":
            return <DraftCard card={card} act={act} />;
        case "reply":
            return <ReplyCard card={card} act={act} />;
        case "needs":
            return <NeedsCard card={card} />;
        case "stats":
            return <StatsCard card={card} />;
        case "unavailable":
            return <UnknownCard cardType={card.card_type} cardRef={card.ref} />;
    }
    return <UnknownCard cardType={type} cardRef={ref} />;
}

/** How often a reply card Parley is still reading is read again. A reading can land without
    changing anything else on screen (a hand-off, a decline), so nothing else would reload it. */
const READING_POLL_MS = 3000;

/** A card in the thread by its ref: loads its data, shows loading and failure, and runs its
    actions through POST /api/act. */
export function ThreadCard({
    type,
    cardRef,
    store,
}: {
    type: string;
    cardRef: string;
    store?: CardStore;
}) {
    const { state, retry, act } = useCard(cardKey(type, cardRef), store);
    const events = useContext(CardEventsContext);
    const reading =
        state.status === "ready" && state.card.type === "reply" && state.card.state === "reading";
    useEffect(() => {
        if (!reading) return;
        const timer = setInterval(() => {
            if (document.visibilityState === "visible") retry();
        }, READING_POLL_MS);
        return () => {
            clearInterval(timer);
        };
    }, [reading, retry]);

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
                <p className="m-0 px-4 py-3 text-[13.5px] text-mute">
                    {state.message ?? "This card is no longer available."}
                </p>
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
