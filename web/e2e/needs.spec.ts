import {
    expect,
    test,
    anotherContacted,
    candidateRow,
    contactedCandidate,
    deliver,
    draftCard,
    messagesOf,
    openAs,
    openDecisions,
    openSearchMenu,
    readyRecruiter,
    resolve,
    reviewItems,
    sentTo,
    personCard,
    personSheet,
    replyCard,
    sourced,
    eventually,
    waitForDecisions,
    waitForSent,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Sourcing and Needs you: starting a search runs its SearchWorkflow, whose first round
   (the fake People Data Labs pool, scored by FakeLLM) asks a person decision for everyone at or
   above the fit line. The recruiter approves, skips and approves a batch from Needs you, with
   the mouse and with the keyboard, and each approval starts that person's CandidateWorkflow. */

test("a sourcing round asks about people; one is approved, one skipped, and the rest approved together", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros", target: 20 });
    const asked = await sourced(request, account, search.id, 3);
    const [first, second] = asked;

    await openAs(page, account, "/needs");
    await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
    await page.getByRole("tab", { name: /^People/ }).click();
    const one = personCard(page, must(first).person_name);
    await expect(one).toBeVisible();
    await one.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(one.getByRole("status")).toHaveText(`Approved ${must(first).person_name}.`);
    // The intro is being written, or already waits for the recruiter under Approve intros, so
    // there's nothing for Send now to act on.
    await expect(one.getByTestId("next-step")).toContainText(
        /^(Writing the intro|Waiting for you)/,
    );
    await expect(one.getByRole("button", { name: "Send now" })).toHaveCount(0);

    const two = personCard(page, must(second).person_name);
    await two.getByRole("button", { name: "Skip", exact: true }).click();
    await expect(two.getByRole("status")).toHaveText(`Skipped ${must(second).person_name}.`);

    await expect
        .poll(
            async () =>
                (await candidateRow(request, account, search.id, must(must(first).candidate_id)))
                    .stage,
        )
        .toBe("approved");
    expect(
        (await candidateRow(request, account, search.id, must(must(second).candidate_id))).stage,
    ).toBe("skipped");

    // Approving starts their CandidateWorkflow, which drafts the intro and asks about it.
    await waitForDecisions(request, account, "message", 1, {
        candidate: must(must(first).candidate_id),
    });

    // Everyone still waiting, approved together.
    const waiting = (await openDecisions(request, account, { kind: "person", search: search.id }))
        .length;
    expect(waiting).toBeGreaterThan(1);
    await page.reload();
    await page.getByRole("tab", { name: /^People/ }).click();
    const all = page.getByRole("button", { name: /^Approve all \d+$/ });
    await expect(all).toBeVisible();
    await all.click();
    await expect(
        page
            .getByRole("status")
            .filter({ hasText: /^Approved \d+ people\. Parley drafts their intros next\.$/ }),
    ).toBeVisible();
    await eventually(
        () => openDecisions(request, account, { kind: "person", search: search.id }),
        (open) => open.length === 0,
        10_000,
        "no person decisions left",
    );

    // The header counts them as approved, with the one approved first.
    await page.goto(`/searches/${search.id}`);
    const strip = (await openSearchMenu(page)).getByRole("list", { name: "Pipeline" });
    await expect(strip.getByRole("button", { name: /Approved/ })).toHaveText(
        `${String(waiting + 1)}Approved`,
    );
});

test("Needs you works from the keyboard: J and K move, A approves, S skips, O and Enter open the person; a skip is moved back from the sheet", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros", target: 20 });
    const asked = await sourced(request, account, search.id, 3);

    await openAs(page, account, "/needs?tab=people");
    const items = reviewItems(page);
    await expect(items.nth(2)).toBeVisible();
    const names = await Promise.all(
        [0, 1, 2].map(async (i) =>
            must(
                await items.nth(i).locator('[data-card="person"]').getAttribute("aria-label"),
            ).replace("Candidate: ", ""),
        ),
    );

    await page.keyboard.press("j");
    await expect(items.nth(0).locator('[data-card="person"]')).toBeFocused();
    await page.keyboard.press("j");
    await expect(items.nth(1).locator('[data-card="person"]')).toBeFocused();
    await page.keyboard.press("k");
    await expect(items.nth(0).locator('[data-card="person"]')).toBeFocused();

    await page.keyboard.press("a");
    await expect(personCard(page, must(names[0])).getByRole("status")).toHaveText(
        `Approved ${must(names[0])}.`,
    );
    await expect(items.nth(0)).toHaveAttribute("data-cleared", "true");
    // Focus moves on to the next one waiting, and S skips it.
    await expect(items.nth(1).locator('[data-card="person"]')).toBeFocused();
    await page.keyboard.press("s");
    await expect(personCard(page, must(names[1])).getByRole("status")).toHaveText(
        `Skipped ${must(names[1])}.`,
    );
    await expect(page.getByTestId("needs-progress")).toContainText("2");

    const rows = (await openDecisions(request, account, { kind: "person", search: search.id })).map(
        (d) => d.person_name,
    );
    expect(rows).not.toContain(names[0]);
    expect(rows).not.toContain(names[1]);
    expect(rows).toContain(names[2]);

    // O opens the person in focus, Escape closes the sheet, and Enter on the card opens it again.
    const third = personCard(page, must(names[2]));
    await expect(third).toBeFocused();
    await page.keyboard.press("o");
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name: must(names[2]), level: 2 })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet).toHaveCount(0);
    await third.getByText(must(names[2]), { exact: true }).first().click();
    await expect(third).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(sheet.getByRole("heading", { name: must(names[2]), level: 2 })).toBeVisible();
    await page.keyboard.press("Escape");

    // The skipped person, moved back to waiting from their sheet, is asked about again.
    const skipped = must(asked.find((d) => d.person_name === names[1]));
    const skippedId = must(skipped.candidate_id);
    await page.goto(`/people?candidate=${skippedId}`);
    await sheet.getByRole("button", { name: "Move back to waiting" }).click();
    await expect(sheet.getByRole("status")).toHaveText(`Moved ${must(names[1])} back to waiting.`);
    await expect
        .poll(async () => (await candidateRow(request, account, search.id, skippedId)).stage)
        .toBe("new");
    await expect
        .poll(async () =>
            (await openDecisions(request, account, { kind: "person", search: search.id })).map(
                (d) => d.person_name,
            ),
        )
        .toContain(names[1]);
    await page.goto("/needs?tab=people");
    await expect(personCard(page, must(names[1]))).toBeVisible();
});

test("E edits the message in focus in Needs you, and Ctrl+Enter saves it", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const [person] = await sourced(request, account, search.id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, {
        candidate: must(must(person).candidate_id),
    });

    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, must(person).person_name);
    await expect(card).toBeVisible();
    await page.keyboard.press("e");
    const form = card.getByRole("form", { name: "Edit draft" });
    await expect(form).toBeVisible();
    const body = form.getByLabel("Message");
    await expect(body).toBeFocused();
    await body.fill("Hi there, a short note about a backend role. Open to a call?");
    await body.press("Control+Enter");
    await expect(form).toHaveCount(0);
    await expect
        .poll(
            async () =>
                (await messagesOf(request, account, must(must(person).candidate_id))).find(
                    (m) => m.key === "step:0",
                )?.body,
        )
        .toContain("a short note about a backend role");
});

test("from the keyboard alone, J, E, typing, Ctrl+Enter and then A once the changes are saved approve the message with what was typed", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const [person] = await sourced(request, account, search.id);
    const candidateId = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, must(person).person_name);
    await expect(card).toBeVisible();
    await page.keyboard.press("j");
    await expect(card).toBeFocused();
    await page.keyboard.press("e");
    const body = card.getByRole("form", { name: "Edit draft" }).getByLabel("Message");
    await expect(body).toBeFocused();
    const before = await body.inputValue();
    await page.keyboard.type(" Talk soon.");
    await expect(body).toHaveValue(`${before} Talk soon.`);
    await page.keyboard.press("Control+Enter");
    await expect(card.getByText("Your changes are saved.")).toBeVisible();
    await page.keyboard.press("a");

    await expect(card.getByTestId("draft-status")).toHaveText(/^Approved\./);
    const intro = async () =>
        (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:0");
    await expect.poll(async () => (await intro())?.status).toMatch(/^(approved|sending|sent)$/);
    expect((await intro())?.body).toBe(`${before} Talk soon.`);
});

test("O opens the person sheet from the draft in focus in Needs you", async ({ page, request }) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const [person] = await sourced(request, account, search.id);
    const candidateId = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, must(person).person_name);
    await expect(card).toBeVisible();
    await page.keyboard.press("j");
    await expect(card).toBeFocused();
    await page.keyboard.press("o");
    await expect(page).toHaveURL(new RegExp(`candidate=${candidateId}`));
    await expect(
        personSheet(page).getByRole("heading", { name: must(person).person_name, level: 2 }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(personSheet(page)).toHaveCount(0);
    await expect(card).toBeFocused();
});

test("O opens the person sheet from the reply in focus in Needs you", async ({ page, request }) => {
    test.slow();
    const { account, candidateId, name } = await contactedCandidate(request);
    await deliver(request, account, candidateId, "What does on-call look like for this team?");
    await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=replies");
    const card = replyCard(page, name);
    await expect(card).toBeVisible();
    await page.keyboard.press("j");
    await expect(card).toBeFocused();
    await page.keyboard.press("o");
    await expect(page).toHaveURL(new RegExp(`candidate=${candidateId}`));
    await expect(personSheet(page).getByRole("heading", { name, level: 2 })).toBeVisible();
});

test("typing in the subject after Enter saves the edit never approves the message", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const [person] = await sourced(request, account, search.id);
    const candidateId = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, must(person).person_name);
    await expect(card).toBeVisible();
    await page.keyboard.press("e");
    const subject = card.getByRole("form", { name: "Edit draft" }).getByLabel("Subject");
    await subject.click();
    await page.keyboard.type(" (update)");
    // Slow the real save down so the recruiter is still typing while it's in flight.
    await page.route("**/api/act", async (route) => {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        await route.continue();
    });
    await page.keyboard.press("Enter");
    await page.keyboard.type(" and a call");

    await expect(card.getByText("Your changes are saved.")).toBeVisible();
    await expect(card.getByTestId("draft-status")).not.toHaveText(/Approved/, { timeout: 3000 });
    const intro = (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:0");
    expect(intro?.status).toBe("draft");
    expect(intro?.subject).toMatch(/ \(update\)$/);
    expect(await sentTo(request, account, candidateId)).toHaveLength(0);
});

test("A marks the hand-off in focus handled, then A sends the answer on the reply in focus", async ({
    page,
    request,
}) => {
    test.slow();
    const c = await contactedCandidate(request);
    const { account, search, candidateId, name } = c;
    const other = await anotherContacted(request, c);
    const otherId = other.candidateId;

    await deliver(request, account, candidateId, "Sounds good, I'd be happy to talk.");
    await deliver(request, account, otherId, "What does on-call look like for this team?");
    await waitForDecisions(request, account, "handoff", 1, { candidate: candidateId });
    await waitForDecisions(request, account, "reply", 1, { candidate: otherId });

    await openAs(page, account, "/needs");
    const handoff = personCard(page, name);
    const reply = replyCard(page, other.name);
    await expect(reply).toBeVisible();
    await page.keyboard.press("j");
    await expect(handoff).toBeFocused();
    await page.keyboard.press("a");
    await expect(handoff.getByRole("status")).toHaveText(
        `Marked handled. ${name} is off Needs you.`,
    );
    await expect(reply).toBeFocused();
    await page.keyboard.press("a");
    await expect(reply.getByTestId("reply-status")).toHaveText(/^Approved\./);

    await expect
        .poll(async () => (await candidateRow(request, account, search.id, candidateId)).stage)
        .toBe("handed_off");
    const [answer] = await waitForSent(request, account, otherId, 2);
    expect(must(answer).text).not.toBe("");
    await page.reload();
    await expect(personCard(page, name)).toHaveCount(0);
    await expect(replyCard(page, other.name)).toHaveCount(0);
});
