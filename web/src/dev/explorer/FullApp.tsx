/* The full-app playground: the recommended setup on every surface, navigated from the real
   sidebar. Today is the digest, Needs you is a queue of decision cards, each search shows its
   overnight work as a ledger with live runs and the new artifacts where they belong, and New
   search starts from one question. Dealing with an item anywhere updates the counts everywhere. */

import { useEffect, useState } from "react";

import { navigate, useLocation, type RouteName } from "@/lib/router";
import { Composer } from "@/thread/Composer";
import { Button } from "@/ui/Button";
import { TopBar } from "@/ui/TopBar";

import {
  CompareCard,
  DigestCard,
  DoneUndo,
  Ledger,
  MiniShortlist,
  ProposalCard,
  QuickChoiceCard,
  RunCard,
  SequenceCard,
} from "./artifacts";
import { DEMO_SEARCHES } from "./demo";
import { AppFrame, Column, ComposerBar, Fx, LocalCard, Me, Say } from "./frame";
import { planFor, statsFor } from "./plans";
import { DemoStoreProvider } from "./store";
import { useWaiting } from "./storeContext";

type At = { name: "today" | "needs" | "new" } | { name: "search"; id: string };

const SHORTLIST = [
  { name: "Maya Okafor", line: "Staff Engineer at Northwind Pay · 9 yrs · Toronto", fit: 92 },
  { name: "Daniel Reyes", line: "Senior Backend Engineer at Brightledger · 7 yrs · Remote", fit: 87 },
  { name: "Priya Natarajan", line: "Backend Lead at Fernpay · 8 yrs · Vancouver", fit: 81 },
];

function parseAt(value: string | null): At {
  if (value === "needs" || value === "new") return { name: value };
  if (value?.startsWith("search:")) return { name: "search", id: value.slice(7) };
  return { name: "today" };
}

function useAt(): [At, (href: string) => void] {
  const { search } = useLocation();
  const at = parseAt(search.get("at"));
  const go = (href: string) => {
    const params = new URLSearchParams(search);
    const value = href.startsWith("/searches/")
      ? `search:${href.slice(10)}`
      : href === "/needs"
        ? "needs"
        : href === "/new"
          ? "new"
          : "";
    if (value) params.set("at", value);
    else params.delete("at");
    navigate(`/dev/explorer?${params.toString()}`, { replace: true });
  };
  return [at, go];
}

function Scroll({ children }: { children: React.ReactNode }) {
  return <div className="min-h-0 flex-1 overflow-auto">{children}</div>;
}

function Today({ go }: { go: (href: string) => void }) {
  const { total } = useWaiting();
  return (
    <>
      <TopBar parts={["Today", "Monday, November 30"]} need={total} />
      <Scroll>
        <Column>
          <p className="m-0 mt-6 mb-4 text-center font-prose text-[30px] leading-[1.15] tracking-[-0.015em]">
            Good morning, Sam
          </p>
          <DigestCard
            time="7:30 AM"
            headline={
              total
                ? `Three searches moved overnight. ${total === 1 ? "One thing needs" : `${total} things need`} you, and none should take more than a minute.`
                : "You're caught up. Parley will keep sourcing and following up, and the next brief is tomorrow at 7:30."
            }
            decide={[
              {
                icon: "users",
                title: "3 people for Senior Backend Engineer",
                sub: "Maya 92, Daniel 87, Priya 81",
                action: "Approve all",
                done: "Approved",
                item: "backend:shortlist",
              },
              {
                icon: "mail",
                title: "Maya's intro is ready",
                sub: "Opens with the ledger migration she led",
                action: "Review",
                onOpen: () => go("/searches/backend"),
              },
              {
                icon: "handoff",
                title: "Hannah asked about pay",
                sub: "Handed to you, follow-ups paused",
                action: "Reply",
                onOpen: () => go("/needs"),
              },
              {
                icon: "message",
                title: "One question about the designer search",
                sub: "Where should Parley look?",
                action: "Answer",
                onOpen: () => go("/searches/designer"),
              },
            ]}
            suggested={[
              {
                icon: "chart",
                title: "Lower Data Engineer's fit line to 75",
                sub: "7 more people would come to you this week",
                action: "Apply",
                done: "Applied",
                item: "data:proposal",
              },
            ]}
            week={{
              label: "Replies",
              sub: "4 of 13 contacted, up from 2 last week",
              trend: [30, 45, 35, 60, 52, 80, 100],
            }}
          />
        </Column>
      </Scroll>
      <ComposerBar
        placeholder="Describe a role, ask about a search, or give an instruction"
        chips={["Which search is slowest?", "Pause Data Engineer"]}
      />
    </>
  );
}

function Queue({ search, children, go }: { search: string; children: React.ReactNode; go: (href: string) => void }) {
  const title = DEMO_SEARCHES.find((s) => s.id === search)?.title ?? search;
  return (
    <div className="mb-8">
      <div className="mb-1 flex items-center text-[12.5px] text-mute">
        {title}
        <button
          type="button"
          onClick={() => go(`/searches/${search}`)}
          className="ml-auto cursor-pointer border-0 bg-transparent p-0 text-[12.5px] text-mute underline decoration-line2 underline-offset-2 hover:text-ink"
        >
          Open search
        </button>
      </div>
      {children}
    </div>
  );
}

function Needs({ go }: { go: (href: string) => void }) {
  const { total, reset } = useWaiting();
  return (
    <>
      <TopBar parts={["Needs you"]} need={total} />
      <Scroll>
        <Column>
          <div className="mt-4 mb-6 flex items-end gap-3">
            <div className="flex-1">
              <h1 className="m-0 font-prose text-[30px] leading-[1.15] font-normal tracking-[-0.015em]">
                {total ? `${total} ${total === 1 ? "thing" : "things"} waiting on you` : "Nothing is waiting on you"}
              </h1>
              <p className="m-0 mt-1 text-[14px] text-mute">
                Each one settles here and in its search. The counts in the sidebar follow.
              </p>
            </div>
            {total ? null : (
              <Button size="sm" onClick={reset}>
                Reset the demo
              </Button>
            )}
          </div>
          <Queue search="backend" go={go}>
            <MiniShortlist people={SHORTLIST} item="backend:shortlist" />
            <Fx title="Draft, intro email" item="backend:draft" />
            <Fx title="Reply, handed to you" item="backend:handoff" />
          </Queue>
          <Queue search="designer" go={go}>
            <QuickChoiceCard
              question="Where should I look for designers?"
              options={["Vancouver only", "Vancouver or remote in BC", "Anywhere in Canada"]}
              item="designer:question"
            />
          </Queue>
          <Queue search="data" go={go}>
            <ProposalCard
              title="Lower the fit line"
              search="Data Engineer"
              from="Fit line 80"
              to="Fit line 75"
              why="12 of the 14 people found this week scored 70 to 79, mostly short on Airflow. At 75, seven more would come to you."
              effect="7 more people would come to you"
              item="data:proposal"
            />
          </Queue>
        </Column>
      </Scroll>
    </>
  );
}

function Backend() {
  return (
    <>
      <TopBar parts={["Senior Backend Engineer, Payments", "Live"]} need={useWaiting().bySearch("backend")} />
      <Scroll>
        <Column>
          <Me
            text="I'm hiring a senior backend engineer for our payments team. Toronto or remote in Canada, six or more years, ideally someone who has worked on ledgers."
            time="Mon 9:40 AM"
          />
          <Say time="Mon 9:41 AM" text="Here's the plan. I started it when you said go.">
            <Fx title="Plan, live" />
          </Say>
          <Say time="Overnight" text="Here's what happened while you were away.">
            <Ledger
              steps={[
                { time: "2:10", text: "Searched People Data Labs with your plan, 41 profiles", role: "Sourcer" },
                {
                  time: "2:14",
                  text: "Skipped 6 people already in this search",
                  role: "Sourcer",
                  detail: "They came from your Recruiter export last week.",
                },
                {
                  time: "2:31",
                  text: "Scored 35, and 3 clear your bar",
                  role: "Sourcer",
                  asks: true,
                  card: <MiniShortlist people={SHORTLIST} item="backend:shortlist" />,
                },
                {
                  time: "2:33",
                  text: "Found and checked Maya's work address",
                  role: "Writer",
                  detail: "Verified before anything is drafted.",
                },
                {
                  time: "2:35",
                  text: "Drafted Maya's intro",
                  role: "Writer",
                  asks: true,
                  card: <Fx title="Draft, intro email" item="backend:draft" />,
                },
                { time: "7:30", text: "Next search tonight at 2:00", role: "Planner", strong: true },
              ]}
            />
          </Say>
          <Say
            speaker="writer"
            time="8:52 AM"
            text="Hannah asked about pay, which your hand-off rules send to you. Her follow-ups are paused."
          >
            <Fx title="Reply, handed to you" item="backend:handoff" />
          </Say>
          <Say
            speaker="sourcer"
            time="Now"
            text="I'm looking for more people with the must-have you added this morning."
          >
            <RunCard
              role="Sourcer"
              search="Senior Backend Engineer"
              steps={["Searched Apollo, 18 profiles", "Skipped 2 already in this search"]}
              active="Scoring 9 of 16"
            />
          </Say>
        </Column>
      </Scroll>
      <ComposerBar
        placeholder="Ask Parley, or paste a LinkedIn profile to add someone"
        chips={["Why these three?", "Search Apollo too"]}
      />
    </>
  );
}

function Designer() {
  return (
    <>
      <TopBar parts={["Staff Product Designer", "Live"]} need={useWaiting().bySearch("designer")} />
      <Scroll>
        <Column>
          <Me text="Start a search for a staff product designer, Vancouver." time="9:40 AM" />
          <Say time="9:41 AM" text="Before I write the plan, one question.">
            <QuickChoiceCard
              question="Where should I look for designers?"
              options={["Vancouver only", "Vancouver or remote in BC", "Anywhere in Canada"]}
              item="designer:question"
            />
          </Say>
          <Me text="Why is Marcus below Lena?" time="11:20 AM" />
          <Say
            time="11:20 AM"
            text="Lena led a design system across four products, a must-have in your plan. I found no design system work for Marcus."
          >
            <CompareCard
              people={[
                { name: "Lena Park", line: "", fit: 91 },
                { name: "Marcus Hale", line: "", fit: 87 },
              ]}
              rows={[
                {
                  label: "Design systems",
                  values: [
                    { text: "Led one", met: true },
                    { text: "None found", met: false },
                  ],
                },
                {
                  label: "Seniority",
                  values: [
                    { text: "8 yrs, 3 leading", met: true },
                    { text: "7 yrs", met: true },
                  ],
                },
                {
                  label: "Location",
                  values: [
                    { text: "Vancouver", met: true },
                    { text: "Victoria", met: true },
                  ],
                },
              ]}
            />
          </Say>
          <Say time="11:24 AM" text="Lena replied on LinkedIn, so I stopped her follow-ups.">
            <SequenceCard
              name="Lena Park"
              state="Paused, she replied"
              steps={[
                { label: "Intro email", when: "Sent Mon 9:04", done: true, icon: "mail" },
                { label: "LinkedIn note", when: "Sent Thu 10:12", done: true, icon: "linkedin" },
                { label: "Follow-up", when: "Stopped", done: false, icon: "clock" },
              ]}
            />
          </Say>
          <Say speaker="writer" time="Thu 9:00 AM" text="Your follow-ups went out on schedule.">
            <DoneUndo text="Sent the Day 4 follow-up to 3 people" />
          </Say>
        </Column>
      </Scroll>
      <ComposerBar placeholder="Ask about these people" chips={["Show the next five", "Compare Sofia and Tom"]} />
    </>
  );
}

function Data() {
  return (
    <>
      <TopBar parts={["Data Engineer", "Paused"]} need={useWaiting().bySearch("data")} />
      <Scroll>
        <Column>
          <Say
            time="7:30 AM"
            text="This search hasn't found anyone new in five days. The pool is thin at your bar, so here's one change and a few other things to try."
          >
            <ProposalCard
              title="Lower the fit line"
              search="Data Engineer"
              from="Fit line 80"
              to="Fit line 75"
              why="12 of the 14 people found this week scored 70 to 79, mostly short on Airflow. At 75, seven more would come to you."
              effect="7 more people would come to you"
              item="data:proposal"
            />
            <LocalCard
              card={statsFor(
                "Data Engineer",
                { sourced: 46, qualified: 9, contacted: 8, replied: 2, interested: 1, handed_off: 0 },
                25,
                [0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
              )}
            />
            <QuickChoiceCard
              question="Or try something else?"
              options={["Add Apollo as a source", "Widen to remote in Canada", "Leave it paused"]}
            />
          </Say>
        </Column>
      </Scroll>
      <ComposerBar placeholder="Ask about this search" chips={["Resume the search", "What's missing most?"]} />
    </>
  );
}

const EXAMPLES = [
  "A senior backend engineer in Toronto",
  "An ICU nurse for nights in Calgary",
  "An enterprise account executive, remote",
  "A licensed electrician in Ottawa",
];

function NewSearch() {
  const [value, setValue] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [stage, setStage] = useState(0);
  useEffect(() => {
    if (!sent) return;
    const a = window.setTimeout(() => setStage(1), 900);
    const b = window.setTimeout(() => setStage(2), 2600);
    return () => {
      window.clearTimeout(a);
      window.clearTimeout(b);
    };
  }, [sent]);

  if (!sent) {
    return (
      <>
        <TopBar parts={["New search"]} />
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center px-5 pb-16">
          <h1 className="m-0 mb-2 text-center font-prose text-[36px] leading-[1.1] font-normal tracking-[-0.02em]">
            Who are you hiring?
          </h1>
          <p className="m-0 mb-6 text-center text-[15px] text-mute">
            Describe the role in a few sentences, or paste or attach a job description.
          </p>
          <div className="w-full max-w-[720px]">
            <Composer
              big
              value={value}
              onChange={setValue}
              onSubmit={(v) => v.trim() && setSent(v.trim())}
              placeholder="I'm hiring a…"
              autonomy="You approve every message before it sends"
            />
            <div className="mt-3 flex flex-wrap justify-center gap-2">
              {EXAMPLES.map((e) => (
                <button
                  key={e}
                  type="button"
                  onClick={() => setSent(e)}
                  className="cursor-pointer rounded-full border border-line2 bg-card px-3 py-1.5 text-[13px] text-mute hover:border-faint hover:text-ink"
                >
                  {e}
                </button>
              ))}
            </div>
          </div>
        </div>
      </>
    );
  }
  return (
    <>
      <TopBar parts={["New search", "Draft"]} />
      <Scroll>
        <Column>
          <Me text={sent} time="Now" />
          {stage < 2 ? (
            <Say time="Now" text="">
              <RunCard
                role="Planner"
                search="New search"
                steps={stage ? ["Read your description"] : []}
                active={stage ? "Writing the plan" : "Reading your description"}
              />
            </Say>
          ) : (
            <Say time="Now" text="Here's the plan. Change anything before I start.">
              <LocalCard card={planFor(sent)} />
            </Say>
          )}
        </Column>
      </Scroll>
      <ComposerBar
        placeholder="Reply to adjust the plan"
        chips={stage === 2 ? ["Make it remote anywhere in Canada", "Raise the fit line to 85"] : []}
      />
    </>
  );
}

function Frame() {
  const [at, go] = useAt();
  const { bySearch } = useWaiting();
  const searches = DEMO_SEARCHES.map((s) => ({ ...s, needs: bySearch(s.id) }));
  const current: { name: RouteName; id?: string } =
    at.name === "search" ? { name: "search", id: at.id } : { name: at.name };
  const key = at.name === "search" ? `search-${at.id}` : at.name;
  return (
    <AppFrame current={current} onGo={go} searches={searches}>
      <div key={key} className="flex min-h-0 flex-1 flex-col">
        {at.name === "today" ? <Today go={go} /> : null}
        {at.name === "needs" ? <Needs go={go} /> : null}
        {at.name === "new" ? <NewSearch /> : null}
        {at.name === "search" && at.id === "backend" ? <Backend /> : null}
        {at.name === "search" && at.id === "designer" ? <Designer /> : null}
        {at.name === "search" && at.id === "data" ? <Data /> : null}
      </div>
    </AppFrame>
  );
}

export function FullApp() {
  return (
    <DemoStoreProvider>
      <Frame />
    </DemoStoreProvider>
  );
}
