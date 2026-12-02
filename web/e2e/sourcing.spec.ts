import { expect, test } from "@playwright/test";

import {
  addPeopleKey,
  eventually,
  openAs,
  openDecisions,
  parleyTurns,
  proposalCards,
  readyRecruiter,
  searchOf,
  startSearch,
  turnsOf,
} from "./helpers";

/* What a sourcing round says when it can't do its job: a people provider refusing the
   recruiter's key (an update with the connection card, and the same fix in Needs you), and a
   search that has spent its provider credits (a suggestion to raise the allowance). */

test("a refused People Data Labs key is posted with its fix, in the thread and in Needs you", async ({ page, request }) => {
  test.slow();
  const { account, search } = await readyRecruiter(request);
  // The fake provider accepts a "revoked" key when it's saved and refuses it when a search runs.
  await addPeopleKey(request, account, "pdl-revoked-key");
  await startSearch(request, account, search.id);
  await eventually(
    () => turnsOf(request, account, search.id),
    (turns) => turns.some((t) => t.kind === "update" && t.cards.some((c) => c.type === "connection")),
    45_000,
    "the refused key posted",
  );

  await openAs(page, account, `/searches/${search.id}`);
  const update = parleyTurns(page, "update").filter({ hasText: "refused your key" });
  await expect(update.first()).toContainText("People Data Labs refused your key");
  await expect(update.first().getByRole("button", { name: "Replace the key" })).toBeVisible();

  await page.goto("/needs?tab=connections");
  await expect(page.getByRole("main")).toContainText("People Data Labs stopped working");
  await expect(page.getByRole("main").getByRole("button", { name: "Replace the key" }).first()).toBeVisible();
});

test("a search out of provider credits stops and suggests raising them; Accept raises them", async ({ page, request }) => {
  test.slow();
  const { account, search } = await readyRecruiter(request, { credits: 0 });
  await startSearch(request, account, search.id);
  const [proposal] = await eventually(
    () => openDecisions(request, account, { kind: "proposal", search: search.id }),
    (open) => open.length > 0,
    45_000,
    "the credits suggestion",
  );
  expect(proposal!.text).toContain("provider credits");
  expect(await openDecisions(request, account, { kind: "person", search: search.id })).toHaveLength(0);

  await openAs(page, account, `/searches/${search.id}`);
  const card = proposalCards(page).last();
  await expect(card).toContainText("has used its 0 provider credits");
  await card.getByRole("button", { name: "Accept" }).click();
  await expect.poll(async () => (await searchOf(request, account, search.id)).rules.credits).toBe(100);
});
