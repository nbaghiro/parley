/* People: everyone across the recruiter's searches, filtered by stage (`?stage=`), each opening
   the person sheet with their profile, fit reasons and one timeline across searches. */

import { PeopleList } from "@/screens/PeopleList";
import { parseFilter, type StageFilter } from "@/lib/peopleView";
import { navigate, useLocation } from "@/lib/router";
import { needsOf, useSearches } from "@/lib/searches";
import { TopBar } from "@/ui/TopBar";

export function People() {
    const location = useLocation();
    const filter = parseFilter(location.search.get("stage"));
    const needs = needsOf(useSearches());

    function setFilter(next: StageFilter) {
        const params = new URLSearchParams(location.search);
        if (next === "all") params.delete("stage");
        else params.set("stage", next);
        const query = params.toString();
        navigate(`/people${query ? `?${query}` : ""}`, { replace: true });
    }

    return (
        <>
            <TopBar parts={["People"]} need={needs} />
            <div className="flex-1 overflow-auto">
                <div className="mx-auto max-w-column px-6 pt-5 pb-24 max-md:px-4">
                    <h1 className="mx-0 mt-3 mb-2 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">
                        People
                    </h1>
                    <p className="m-0 mb-5 max-w-[60ch] text-[15px] leading-[1.55] text-mute">
                        Everyone across your searches. Open a person to see their fit, what happens
                        next and everything sent and received.
                    </p>
                    <PeopleList filter={filter} onFilter={setFilter} />
                </div>
            </div>
        </>
    );
}
