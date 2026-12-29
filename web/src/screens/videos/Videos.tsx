/* /videos: short product videos kept for later use. Not linked from the site and marked noindex.
   Each loops one flow in the app; they start when scrolled into view. */

import { useEffect } from "react";

import { BriefVideo, NewSearchVideo, ReplyVideo, RulesVideo, ShortlistVideo } from "./flows";

const VIDEOS = [
    {
        id: "new-search",
        title: "Start a search from Today",
        body: "Describe a role in the Today prompt. Parley opens a new search, drafts a plan, takes a change in chat and starts searching.",
        length: "19s",
        Video: NewSearchVideo,
    },
    {
        id: "reply",
        title: "Rewrite a reply in chat",
        body: "A candidate asks about pay and Parley hands it over. Tell Parley what to say, approve the shorter answer, and the candidate replies.",
        length: "19s",
        Video: ReplyVideo,
    },
    {
        id: "brief",
        title: "Ask the morning brief",
        body: "Ask which searches are stalling and why, then pause one search and lower another's daily limit in one message.",
        length: "19s",
        Video: BriefVideo,
    },
    {
        id: "shortlist",
        title: "Review a shortlist",
        body: "Open a candidate to see the reasons behind their score, approve or skip them, and approve the rest together.",
        length: "18s",
        Video: ShortlistVideo,
    },
    {
        id: "rules",
        title: "Change ground rules in chat",
        body: "Ask for no weekend sends and a lower daily limit. Parley shows the change, you apply it, and Ground rules updates.",
        length: "17s",
        Video: RulesVideo,
    },
];

export function Videos() {
    useEffect(() => {
        const title = document.title;
        document.title = "Product videos · Parley";
        const robots = document.createElement("meta");
        robots.name = "robots";
        robots.content = "noindex, nofollow";
        document.head.appendChild(robots);
        return () => {
            document.title = title;
            robots.remove();
        };
    }, []);

    return (
        <div data-theme="light" className="min-h-full overflow-auto bg-bg font-ui text-ink">
            <div className="mx-auto max-w-[1180px] px-4 py-14 sm:px-6">
                <h1 className="m-0 mb-2 font-prose text-[40px] leading-[1.1] font-normal tracking-[-0.02em]">
                    Product videos
                </h1>
                <p className="m-0 mb-12 max-w-[640px] text-[16px] leading-[1.6] text-mute">
                    Short loops of single flows, kept here for later use on the site and in
                    onboarding. This page isn't linked from anywhere. People and companies in the
                    videos are samples.
                </p>
                <ol className="m-0 grid list-none gap-20 p-0">
                    {VIDEOS.map(({ id, title, body, length, Video }, i) => (
                        <li key={id} id={id} className="scroll-mt-8">
                            <div className="mb-5 flex flex-wrap items-baseline gap-x-4 gap-y-1">
                                <span className="font-mono text-[12px] text-mute">0{i + 1}</span>
                                <h2 className="m-0 text-[19px] font-semibold">{title}</h2>
                                <span className="font-mono text-[12px] text-faint">{length}</span>
                                <p className="m-0 w-full max-w-[720px] text-[15px] leading-[1.6] text-mute">
                                    {body}
                                </p>
                            </div>
                            <Video />
                        </li>
                    ))}
                </ol>
            </div>
        </div>
    );
}
