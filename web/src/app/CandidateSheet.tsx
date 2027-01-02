/* The person sheet over any signed-in page: `?candidate=<id>` in the URL opens it on that person
   in that search, through the same card store as the thread, so an approval here updates the
   people card behind it at once. At the top is the next-step line with its controls; under the
   profile and fit reasons sit what's waiting on the recruiter, the other searches the person is
   in, and one timeline across searches (PersonTimeline). */

import { PersonTimeline } from "@/app/PersonTimeline";
import { PersonCard } from "@/cards/PersonCard";
import { personKey } from "@/cards/people";
import { afterAct } from "@/cards/afterAct";
import { CardPlacementContext } from "@/cards/types";
import { candidateIn, closeCandidate, returnFocusFromSheet } from "@/lib/candidate";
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
        <Sheet title="Person" onClose={closeCandidate} onClosed={returnFocusFromSheet}>
            <SheetBody key={id} id={id} />
        </Sheet>
    );
}

function SheetBody({ id }: { id: string }) {
    const { state, retry, act } = useCard(personKey(id));

    if (state.status === "ready" && state.card.type === "person") {
        const person = state.card;
        return (
            <CardPlacementContext.Provider
                value={{
                    place: "sheet",
                    onClose: closeCandidate,
                    extra: person.person_id ? (
                        <PersonTimeline
                            key={person.person_id}
                            personId={person.person_id}
                            candidateId={id}
                            canLogReply={person.can_log_reply}
                            onLogReply={async (body) => {
                                afterAct(await act("log_reply", { body }));
                            }}
                        />
                    ) : null,
                }}
            >
                <PersonCard
                    card={person}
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
                <span className="text-[15px] font-semibold">Person</span>
                <IconButton label="Close the sheet" onClick={closeCandidate}>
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
                                ? "This person's details can't be shown here yet."
                                : (state.message ??
                                  "This person couldn't be found. They may have been removed, or they belong to another account.")}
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
