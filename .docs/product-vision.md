# Parley: product vision

How the finished product works, agreed 2026-12-01. `data-model.md` holds the tables behind it and
`agent-runtime.md` the agents and workflows that run it.

Parley runs each search end to end. The recruiter sets the direction and the limits, and Parley
does the work: it finds people, scores them, writes to them, follows up, answers routine replies
and hands over the people who are interested. It asks the recruiter at the points they've chosen,
and whenever it isn't sure.

## Principles

1. **Everything running shows its next step.** Every search and every candidate has one line
   saying what happens next and when, for example "Follow-up 2 to Priya sends Thu 9:00 AM unless
   Priya replies", with Pause, Send now and Edit beside it.
2. **One place for everything that needs the recruiter.** Every decision from every search lands
   in Needs you as a card. Acting on the card lets the waiting work continue.
3. **Parley reports, the recruiter doesn't watch.** Work done within the rules appears in the
   morning brief, the search's thread and Activity. Anything outside the rules becomes a
   decision.
4. **Nothing acts on a timeout.** If a decision isn't answered, Parley holds and mentions it once
   in the brief. It never sends because time ran out.

## Autonomy

Each search has an autonomy level, with a default in Ground rules.

| Level | The recruiter approves | Parley does alone |
|---|---|---|
| Review everything | Each person, message and answer | Sourcing, scoring and drafting |
| Approve intros (default) | Each person and their first message | Follow-ups on schedule and routine answers |
| Autopilot | Only exceptions | Sourcing, contacting, follow-ups and routine answers |

At every level:

- the daily limit, quiet hours and the never-contact list apply;
- interest, pay, visas, terms and anything Parley rates as low confidence go to the recruiter;
- every send has a short grace period with Cancel;
- Pause works on everything, one search or one person.

Parley may answer these reply intents alone under Approve intros and Autopilot: "not now" (it
schedules a check-in), questions the brief answers, and opt-outs. Interest becomes a hand-off.
Hand-offs stop at "interested" at launch; booking calls through a connected calendar comes next.

## What needs the recruiter

| Decision | The recruiter can |
|---|---|
| A person Parley found | Approve or skip |
| A message | Approve, edit or discard. Discarding an intro also skips the person |
| A reply with a drafted answer | Send it, edit it or take over |
| A hand-off | Mark it handled or reply themselves |
| A proposal, such as a rubric change | Accept or dismiss |
| The people an exclusion had stopped, after it's removed | Resume them all or dismiss |

Raising a search's fit line takes the people now below it out of Needs you, and anyone already
approved stays approved. Removing an exclusion puts the people it had stopped on one card, and
Resume picks each of them up where they stopped.

Failed connections (Gmail disconnected, a provider key rejected) also show in Needs you, with
their fix. Needs you is ordered by urgency, hand-offs first, and supports the keyboard (J and K
to move, A approve, E edit, S skip) and approving a batch at once.

## Screens

The Focus layout stays: a sidebar, one 720px column and cards.

- **Today**: greeting, a two-sentence brief of what happened, the top of Needs you, and the
  composer. Sending anything turns it into the Today conversation.
- **Needs you**: every open decision.
- **Searches**: each search has a header with its status line ("Running · 18 in outreach · next
  send tomorrow 9:00 AM"), a pipeline strip (Found, Approved, Contacted, Replied, Interested,
  Handed off) and its autonomy level. Below is the thread with Parley about the role, where
  Parley also posts on its own when something is worth knowing. Two more views sit behind a small
  switch: Pipeline (people by stage) and Plan (brief, rubric, sequence and the search's rules).
- **People**: everyone across searches, filtered by stage.
- **The person sheet**: profile and fit reasons, one timeline of everything sent, received and
  scheduled, and the next-step line with its controls at the top.
- **Activity**: what Parley and the recruiter did, across searches.
- **Ground rules**: limits, quiet hours, exclusions, the default autonomy level, which replies
  Parley may answer alone, the never-contact list and recent decisions.

## A search over its life

1. **Plan.** The recruiter pastes or attaches a role. Parley drafts the plan card, the recruiter
   adjusts it and presses Start.
2. **Running.** Parley keeps about the target number of people in outreach (20 by default),
   sourcing more when the pipeline thins. Each approved person gets their own sequence.
3. **Replies.** A reply stops that person's follow-ups. Routine replies are answered within the
   rules, and interest becomes a hand-off.
4. **Pause.** Everything stops where it is and resumes from the same point.
5. **Close.** Filled or cancelled. Parley stops every sequence and proposes a short closing note
   to the people who replied and are still in conversation.

Proactive work: the morning brief, topping up a thin pipeline, follow-ups on time, noticing a
search that has gone quiet, proposing rubric changes from what the recruiter approves and skips,
a daily email digest, and an immediate email for each hand-off.
