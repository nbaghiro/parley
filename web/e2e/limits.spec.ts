import { expect, test } from "@playwright/test";

import {
  candidateRow,
  draftCard,
  eventually,
  messagesOf,
  openAs,
  outboxOf,
  personSheet,
  quietAroundNow,
  readyRecruiter,
  resolve,
  sentTo,
  sourced,
  waitForCandidate,
  waitForDecisions,
  waitForSent,
} from "./helpers";

/* The mailbox's limits hold sends at every autonomy level: quiet hours and the daily limit both
   wait on the real clock (TIME_SCALE doesn't shorten them), so an approved email stays approved
   with the time it will go, and nothing reaches Gmail, not even with Send now. Changing the
   limits in Ground rules wakes the held sends, which go once the new rules allow them. */

test("an intro approved in quiet hours waits, Send now doesn't override them, and ending them in Ground rules sends it", async ({ page, request }) => {
  test.slow();
  const { account, search } = await readyRecruiter(request, { quiet: quietAroundNow() });
  const [person] = await sourced(request, account, search.id);
  const candidate = person!.candidate_id!;
  await resolve(request, account, person!.id, "approve");
  const [intro] = await waitForDecisions(request, account, "message", 1, { candidate });
  await resolve(request, account, intro!.id, "approve");

  await waitForCandidate(request, account, search.id, candidate, (r) => r.next_step?.kind === "send" && r.next_step.at !== null, 30_000, "the send held");
  await page.waitForTimeout(6_000);
  expect(await sentTo(request, account, candidate)).toHaveLength(0);
  expect((await messagesOf(request, account, candidate)).find((m) => m.key === "step:0")?.status).toBe("approved");

  await openAs(page, account, `/people?candidate=${candidate}`);
  const sheet = personSheet(page);
  await expect(sheet.getByTestId("next-step")).toContainText(/^Intro to \S+ sends /);
  await sheet.getByRole("button", { name: "Edit" }).click();
  await expect(draftCard(sheet, person!.person_name).getByTestId("draft-status")).toContainText("It's within your quiet hours.");
  await sheet.getByRole("button", { name: "Send now" }).click();
  await expect(sheet.getByRole("status")).toHaveText("Sending now.");
  await page.waitForTimeout(5_000);
  expect(await sentTo(request, account, candidate)).toHaveLength(0);

  // The same start and end mean no quiet hours.
  await page.goto("/rules");
  await expect(page.getByTestId("quiet-now")).toContainText("It's quiet hours now");
  await page.getByLabel("Don't send between").fill("00:00");
  await page.getByLabel("and", { exact: true }).fill("00:00");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByTestId("quiet-now")).toContainText("It isn't quiet hours now.");
  await waitForSent(request, account, candidate, 1, 20_000);
});

test("the daily limit holds the next intro once today's sends are used, and raising it sends it", async ({ page, request }) => {
  test.slow();
  const { account, search } = await readyRecruiter(request, { dailyLimit: 1, target: 20 });
  const asked = await sourced(request, account, search.id, 2);
  const [a, b] = asked.map((d) => d.candidate_id!);
  for (const d of asked.slice(0, 2)) await resolve(request, account, d.id, "approve");
  const intros = await waitForDecisions(request, account, "message", 2, { search: search.id });
  for (const d of intros.filter((i) => i.candidate_id === a || i.candidate_id === b)) await resolve(request, account, d.id, "approve");

  const [first] = await eventually(() => outboxOf(request, account), (rows) => rows.length > 0, 45_000, "the first intro sent");
  const held = first!.candidate_id === a ? b! : a!;
  await waitForCandidate(request, account, search.id, held, (r) => r.next_step?.kind === "send" && r.next_step.at !== null, 30_000, "the second intro held");
  await page.waitForTimeout(8_000);
  expect(await outboxOf(request, account)).toHaveLength(1);
  expect((await candidateRow(request, account, search.id, held)).stage).toBe("approved");

  // Ground rules says the limit is used; raising it lets the held intro go.
  await openAs(page, account, "/rules");
  await expect(page.getByRole("main")).toContainText("1 of 1 sent today");
  await page.getByLabel("Send at most").fill("5");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await waitForSent(request, account, held, 1, 20_000);
});
