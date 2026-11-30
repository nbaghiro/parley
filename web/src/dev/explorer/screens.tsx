/* The explorer's screens. Each one is a whole app surface with demo content; variants show the
   same facts laid out differently, so designs can be compared before one is ported. */

import type { ReactNode } from "react";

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
import { Column, ComposerBar, Fx, Me, Say } from "./frame";

const SHORTLIST = [
  { name: "Maya Okafor", line: "Staff Engineer at Northwind Pay · 9 yrs · Toronto", fit: 92 },
  { name: "Daniel Reyes", line: "Senior Backend Engineer at Brightledger · 7 yrs · Remote", fit: 87 },
  { name: "Priya Natarajan", line: "Backend Lead at Fernpay · 8 yrs · Vancouver", fit: 81 },
];

function Scroll({ children }: { children: ReactNode }) {
  return <div className="min-h-0 flex-1 overflow-auto">{children}</div>;
}

function Greeting({ summary }: { summary: string }) {
  return (
    <div className="pt-10 pb-6 text-center max-md:pt-4">
      <p className="m-0 mb-2 text-[13px] text-faint">Monday, November 30</p>
      <h1 className="m-0 mb-3 font-prose text-[40px] leading-[1.1] font-normal tracking-[-0.02em] max-md:text-[30px]">
        What should we work on, Sam?
      </h1>
      <p className="mx-auto m-0 max-w-[560px] font-prose text-[17px] leading-[1.55] text-mute">{summary}</p>
    </div>
  );
}

export function TodayCurrent() {
  return (
    <>
      <TopBar parts={["Today", "Morning brief"]} need={4} />
      <Scroll>
        <Column>
          <Greeting summary="4 things are waiting on you: 3 people to review and 1 reply to answer. Two searches moved overnight." />
          <ComposerInline placeholder="Describe a role, ask about a search, or give an instruction" />
          <Fx title="Needs you, waiting" />
          <Fx title="Stats, every search" />
        </Column>
      </Scroll>
    </>
  );
}

function ComposerInline({ placeholder }: { placeholder: string }) {
  return (
    <div className="-mx-5 max-md:-mx-1">
      <ComposerBar placeholder={placeholder} autonomy="You approve each intro, and follow-ups send on schedule" />
    </div>
  );
}

export function TodayDigest() {
  return (
    <>
      <TopBar parts={["Today", "Monday, November 30"]} need={4} />
      <Scroll>
        <Column>
          <div className="pt-6" />
          <DigestCard
            time="7:30 AM"
            headline="Two searches moved overnight. Four things need you, and none should take more than a minute."
            decide={[
              {
                icon: "users",
                title: "3 people for Senior Backend Engineer",
                sub: "Maya 92, Daniel 87, Priya 81",
                action: "Approve all",
                done: "Approved",
              },
              {
                icon: "mail",
                title: "Maya's intro is ready",
                sub: "Opens with the ledger migration she led",
                action: "Review",
              },
              {
                icon: "handoff",
                title: "Hannah asked about pay",
                sub: "Handed to you, follow-ups paused",
                action: "Reply",
              },
            ]}
            suggested={[
              {
                icon: "chart",
                title: "Lower Data Engineer's fit line to 75",
                sub: "7 more people would come to you this week",
                action: "Apply",
                done: "Applied",
              },
            ]}
            week={{
              label: "Replies",
              sub: "4 of 13 contacted, up from 2 last week",
              trend: [30, 45, 35, 60, 52, 80, 100],
            }}
          />
          <p className="mt-4 text-center text-[13px] text-faint">Ask about any line, or describe a new role below.</p>
        </Column>
      </Scroll>
      <ComposerBar placeholder="Describe a role, ask about a search, or give an instruction" />
    </>
  );
}

function SearchTop() {
  return <TopBar parts={["Senior Backend Engineer, Payments", "Live"]} need={3} />;
}

export function SearchCards() {
  return (
    <>
      <SearchTop />
      <Scroll>
        <Column>
          <Me text="I'm hiring a senior backend engineer for our payments team. Toronto or remote in Canada, six or more years, ideally someone who has worked on ledgers." />
          <Say time="9:41 AM" text="Here's the plan. Change anything before I start.">
            <Fx title="Plan, live" />
          </Say>
          <Say speaker="sourcer" time="7:02 AM" text="I scored 38 people overnight. These clear your bar.">
            <Fx title="People, proposed" />
          </Say>
          <Say
            speaker="writer"
            time="7:15 AM"
            text="Maya led the ledger migration at Lumen Pay, so I opened with that."
          >
            <Fx title="Draft, intro email" />
          </Say>
          <Say
            speaker="writer"
            time="8:40 AM"
            text="Fatima asked about on-call. Here's an answer to check before it goes."
          >
            <Fx title="Reply, with an answer drafted" />
          </Say>
        </Column>
      </Scroll>
      <ComposerBar
        placeholder="Ask Parley, or paste a LinkedIn profile to add someone"
        chips={["Show me the proposed people", "Lower the fit line to 75"]}
      />
    </>
  );
}

export function SearchLedger() {
  return (
    <>
      <SearchTop />
      <Scroll>
        <Column>
          <Say time="Overnight" text="Here's what happened while you were away. Two things need you.">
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
                  card: <MiniShortlist people={SHORTLIST} />,
                },
                {
                  time: "2:33",
                  text: "Found and checked Maya's work address",
                  role: "Writer",
                  detail: "maya.okafor@northwindpay.example, verified by MillionVerifier.",
                },
                {
                  time: "2:35",
                  text: "Drafted Maya's intro",
                  role: "Writer",
                  asks: true,
                  card: <Fx title="Draft, intro email" />,
                },
                {
                  time: "6:52",
                  text: "Hannah Lee asked about pay, so she's handed to you",
                  role: "Writer",
                  detail: "Follow-ups to Hannah are paused. Her reply is in Needs you.",
                },
                { time: "7:30", text: "Next search tonight at 2:00", role: "Planner", strong: true },
              ]}
            />
          </Say>
          <Say speaker="sourcer" time="Now" text="I'm looking for more people with your new must-have.">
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

export function NewArtifacts() {
  return (
    <>
      <TopBar parts={["Staff Product Designer", "Live"]} need={1} />
      <Scroll>
        <Column>
          <Me text="Start a search for a staff product designer, Vancouver." />
          <Say time="9:41 AM" text="Before I write the plan, one question.">
            <QuickChoiceCard
              question="Where should I look?"
              options={["Vancouver only", "Vancouver or remote in BC", "Anywhere in Canada", "Something else"]}
            />
          </Say>
          <Me text="Why is Marcus below Lena?" time="11:20 AM" />
          <Say
            time="11:20 AM"
            text="Lena led a design system across four products, which is a must-have in your plan. I found no design system work for Marcus."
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
          <Say time="Tue 7:30 AM" text="The pool is thin for this one. One change would help.">
            <ProposalCard
              title="Lower the fit line"
              search="Staff Product Designer"
              from="Fit line 85"
              to="Fit line 80"
              why="12 of the 14 people found this week scored 80 to 84, mostly short on research leadership. At 80, six more would come to you."
              effect="6 more people would come to you"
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
