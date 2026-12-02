import { expect, test } from "@playwright/test";

import {
  activityOf,
  contactedCandidate,
  draftCard,
  eventually,
  firstName,
  messagesOf,
  openAs,
  parleyTurns,
  personCard,
  readyRecruiter,
  replied,
  resolve,
  searchOf,
  send,
  sentTo,
  sourced,
  startSearch,
  turnsOf,
  waitForDecisions,
  type Decision,
} from "./helpers";

/* More of what the recruiter asks Parley in a search's thread (FakeLLM's Planner,
   api/app/agents/fake.py): find more people like someone, rewrite a draft, what happened with a
   person, and a standing instruction for the guidance, which the Guard then holds Parley to. */

test("Find more people like someone adds their title to the criteria and runs another round", async ({ page, request }) => {
  test.slow();
  const { account, search } = await readyRecruiter(request, { autonomy: "intros", target: 20, line: 50 });
  const [first] = await sourced(request, account, search.id, 2);
  const rounds = (await turnsOf(request, account, search.id)).filter((t) => t.kind === "update").length;

  await openAs(page, account, `/searches/${search.id}`);
  await send(page, `Find more people like ${first!.person_name}`);
  await replied(page);
  await expect(parleyTurns(page).last()).toContainText("I've asked the search to look for more people");
  expect((await searchOf(request, account, search.id)).brief.criteria.value.nice.length).toBeGreaterThan(0);
  await eventually(
    () => turnsOf(request, account, search.id),
    (turns) => turns.filter((t) => t.kind === "update").length > rounds,
    45_000,
    "another sourcing round",
  );
});

test("Make the intro shorter rewrites the waiting draft, which still waits for approval", async ({ page, request }) => {
  test.slow();
  const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
  const [person] = await sourced(request, account, search.id);
  await resolve(request, account, person!.id, "approve");
  await waitForDecisions(request, account, "message", 1, { candidate: person!.candidate_id! });
  const before = (await messagesOf(request, account, person!.candidate_id!)).find((m) => m.key === "step:0")!;

  await openAs(page, account, `/searches/${search.id}`);
  await send(page, `Make the intro to ${person!.person_name} shorter`);
  await replied(page);
  await expect(parleyTurns(page).last()).toContainText(`I've rewritten the draft to ${firstName(person!.person_name)}`);
  const after = (await messagesOf(request, account, person!.candidate_id!)).find((m) => m.key === "step:0")!;
  expect(after.id).toBe(before.id);
  expect(after.status).toBe("draft");
  expect(after.body).not.toBe(before.body);
  expect((await waitForDecisions(request, account, "message", 1, { candidate: person!.candidate_id! })).length).toBe(1);
});

test("What happened with someone answers from their timeline, with their card", async ({ page, request }) => {
  test.slow();
  const { account, search, name } = await contactedCandidate(request);
  await openAs(page, account, `/searches/${search.id}`);
  await send(page, `What happened with ${name}?`);
  await replied(page);
  const answer = parleyTurns(page).last();
  await expect(answer).toContainText(`${firstName(name)} is contacted. 1 message has gone to them.`);
  await expect(personCard(answer, name)).toBeVisible();
});

test("a guidance line from chat is kept, and the Guard holds an Autopilot intro that breaks it", async ({ page, request }) => {
  test.slow();
  const { account, search } = await readyRecruiter(request, { autonomy: "autopilot" });
  await openAs(page, account, `/searches/${search.id}`);
  await send(page, "Never mention hiring.");
  await replied(page);
  await expect(parleyTurns(page).last()).toContainText("I've added that to the plan's guidance");
  expect((await searchOf(request, account, search.id)).brief.guidance.value).toContain("Never mention hiring.");

  // Autopilot approves the first person and drafts their intro; the Guard reads it before it
  // goes, finds "hiring" in it, and asks the recruiter instead.
  await startSearch(request, account, search.id);
  const [held] = await waitForDecisions(request, account, "message", 1, { search: search.id });
  expect((held as Decision & { payload: { guard?: string } }).payload.guard).toContain("Never mention hiring.");
  expect(held!.text).toContain("Never mention hiring.");
  await page.waitForTimeout(6_000);
  expect(await sentTo(request, account, held!.candidate_id!)).toHaveLength(0);

  await openAs(page, account, "/needs?tab=drafts");
  await expect(draftCard(page, held!.person_name)).toContainText("Parley held this back for you to read.");
  const activity = await activityOf(request, account, held!.candidate_id!);
  expect(activity.some((a) => a.text.startsWith("Held the intro to"))).toBe(true);
});
