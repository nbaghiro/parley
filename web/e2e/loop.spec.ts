import { expect, test } from "@playwright/test";

import {
  JOB_DESCRIPTION,
  JOB_TITLE,
  apiGet,
  candidateId,
  deliverReply,
  eventually,
  firstSearch,
  messagesOf,
  openAs,
  outboxOf,
  newAccount,
  peopleCard,
  planCard,
  readReply,
  recordedReply,
  replyCard,
  send,
  sidebar,
  stageOf,
  thread,
  todayHeading,
} from "./helpers";

/* The whole loop (plan section 12, and M6's local demo) in one pass on the real stack, as a
   recruiter who has just signed up: set the ground rules and connect Gmail, paste a job
   description on Today, change the plan in chat, start the search, paste a LinkedIn profile,
   approve the person, approve the intro the Writer drafts, get a reply through the fake Gmail,
   send Parley's answer, then take over when the candidate writes again. FakeLLM, fake Gmail,
   Findymail and MillionVerifier stand in for every live service. */

const PROFILE = [
  "Rosa Delgado",
  "Staff Data Engineer at Lakeview | Airflow, Spark, Python",
  "Vancouver, British Columbia, Canada Contact info",
  "About",
  "Data engineer who runs the pricing pipelines at Lakeview.",
  "Experience",
  "Staff Data Engineer",
  "Lakeview · Full-time",
  "Jan 2020 - Present · 5 yrs",
  "Vancouver, British Columbia, Canada",
  "Skills",
  "Airflow",
  "Spark",
  "Python",
].join("\n");

const ROSA = "Rosa Delgado";
const WAIT = { timeout: 20_000 };

test("a new recruiter runs a role from Today to a hand-off, with every provider faked", async ({ page, request }) => {
  test.setTimeout(120_000);
  const account = await newAccount(request, "new");

  // Ground rules: no quiet hours, so an approved email goes on the worker's next tick.
  await openAs(page, account, "/rules");
  await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
  await page.getByLabel("Don't send between").fill("08:00");
  await page.getByLabel("and", { exact: true }).fill("08:00");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();

  // Settings: every email carries a footer with a postal address, so it's filled in first.
  await page.goto("/settings");
  await page.getByLabel("Postal address").fill("100 King St W, Toronto ON");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  await page.goto("/rules");

  // Gmail, connected from the same page through the fake consent screen.
  await page.getByRole("region", { name: "Gmail" }).getByRole("button", { name: "Connect Gmail" }).click();
  await expect(page).toHaveURL(/\/rules$/, WAIT);
  await expect(page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status")).toHaveText(/^Connected/);

  // Today: paste the job description, and Parley writes a plan.
  await page.goto("/");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await send(page, JOB_DESCRIPTION);
  await expect(planCard(page, JOB_TITLE).first()).toBeVisible(WAIT);
  const searchLink = sidebar(page).getByRole("navigation", { name: "Searches" }).getByRole("link", { name: JOB_TITLE });
  await expect(searchLink).toBeVisible();
  const search = await firstSearch(request, account);

  // The search's own thread: change the plan in chat, then start it from the card.
  await searchLink.click();
  await expect(page).toHaveURL(new RegExp(`/searches/${search.id}$`));
  const card = planCard(page, JOB_TITLE).first();
  await expect(card).toBeVisible(WAIT);
  await send(page, "Change the location to Toronto");
  await expect(thread(page).getByText("Done. I updated the role section.")).toBeVisible(WAIT);
  await expect(card.getByRole("region", { name: "Role", exact: true })).toContainText("Toronto");
  await card.getByRole("button", { name: "Start search" }).click();
  await expect(card.getByText("Live", { exact: true })).toBeVisible();
  expect((await firstSearch(request, account)).status).toBe("live");

  // Import: a pasted LinkedIn profile is scored onto a people card.
  await send(page, PROFILE);
  const people = peopleCard(page, "1 new person");
  await expect(people).toBeVisible(WAIT);
  const rosa = await candidateId(request, account, search.id, ROSA);
  expect(await stageOf(request, account, rosa)).toBe("new");

  // Approve her, and the Writer finds and verifies her address and drafts an intro.
  await people.getByRole("checkbox", { name: `Select ${ROSA}` }).click();
  await people.getByRole("button", { name: "Approve selected" }).click();
  await expect.poll(() => stageOf(request, account, rosa)).toBe("approved");
  const intro = thread(page).getByRole("region", { name: `Intro email to ${ROSA}` });
  await expect(intro).toBeVisible(WAIT);
  await expect(intro).toContainText("To rosa.delgado@lakeview.example, verified");

  // Send: approving the intro sends it from Gmail on the worker's next tick.
  await intro.getByRole("button", { name: "Approve and send" }).click();
  await expect(intro.getByTestId("draft-status")).toHaveText(/^Approved\./);
  const outbox = await eventually(
    () => outboxOf(request, account),
    (rows) => rows.some((r) => r.candidate_id === rosa),
    WAIT.timeout,
  );
  expect(outbox.find((r) => r.candidate_id === rosa)!.to).toBe("rosa.delgado@lakeview.example");
  await expect.poll(() => stageOf(request, account, rosa), WAIT).toBe("contacted");

  // Receive a reply: the mail job records it, follow-ups stop and the Writer drafts an answer.
  await deliverReply(request, account, rosa, "Sounds good, happy to talk this week.");
  const reply = await recordedReply(request, account, rosa);
  const read = await readReply(request, account, reply.id, true);
  expect(read.intent).toBe("interested");
  expect(read.answer?.status).toBe("draft");
  const waitingAfterReply = (await messagesOf(request, account, rosa)).filter((m) => m.speaker !== "candidate" && (m.status === "draft" || m.status === "approved") && m.id !== read.answer!.message_id);
  expect(waitingAfterReply).toEqual([]);

  // Answer from Needs you.
  await page.goto("/needs");
  const answerCard = replyCard(page, ROSA);
  await expect(answerCard).toBeVisible(WAIT);
  await answerCard.getByRole("button", { name: "Send answer" }).click();
  await expect(answerCard.getByTestId("reply-status")).toHaveText(/^(Approved\.|Answer sent)/);
  await eventually(
    () => outboxOf(request, account),
    (rows) => rows.some((r) => r.message_id === read.answer!.message_id),
    WAIT.timeout,
  );

  // She writes again, and the recruiter takes over from the card.
  await deliverReply(request, account, rosa, "Thursday at 2pm works. What's the salary range?");
  const second = await eventually(
    () => messagesOf(request, account, rosa),
    (rows) => rows.filter((m) => m.speaker === "candidate").length === 2,
    WAIT.timeout,
  );
  const secondId = second.filter((m) => m.speaker === "candidate").at(-1)!.id;
  await readReply(request, account, secondId, false);
  await page.goto(`/candidates/${rosa}`);
  const latest = replyCard(page, ROSA).filter({ has: page.getByRole("button", { name: "Take over" }) });
  await expect(latest).toBeVisible(WAIT);
  await latest.getByRole("button", { name: "Take over" }).click();
  await latest.getByRole("button", { name: "Take over" }).last().click();
  const handed = replyCard(page, ROSA).filter({ hasText: "You took over." });
  await expect(handed.getByRole("status")).toHaveText("Rosa is handed to you.");
  await expect(handed).toContainText("Parley stopped follow-ups to Rosa and won't answer for you.");
  expect(await stageOf(request, account, rosa)).toBe("handed_off");

  // The decisions are on Ground rules, newest first, with the hand-off among them.
  const log = await apiGet<{ entries: { verb: string; data?: Record<string, unknown> }[] }>(request, account, "/api/log?decisions=true");
  expect(log.entries.some((e) => e.verb === "stage.changed" && e.data?.to === "handed_off")).toBe(true);
  await page.goto("/rules");
  await expect(page.getByLabel("Recent decisions", { exact: true }).last()).toContainText(ROSA, WAIT);
});
