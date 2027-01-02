import {
    expect,
    test,
    deliver,
    draftCard,
    INTRO_AND_FOLLOW_UP,
    planCard,
    openAs,
    openDecisions,
    readyRecruiter,
    replyCard,
    resolve,
    sourced,
    personSheet,
    holds,
    personCard,
    searchOf,
    sentTo,
    eventually,
    waitForDecisions,
    waitForSent,
    expectStatus,
    waitForCandidate,
    waitsOnRecruiter,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Review everything, the most careful autonomy level: Parley drafts every step but sends none
   of them until the recruiter approves it. The recruiter picks it on the search's plan card
   and starts the search; the person, the intro, the follow-up on its day and the answer to a
   reply each wait in Needs you. The answer is edited on its reply card before it goes, and what
   goes is the edited text. Switching a search from asking first to Autopilot lets the intros
   already waiting go, while a pause still holds them. (Approve intros is covered by
   outreach.spec.ts and Autopilot by autopilot.spec.ts.) */

test("under Review everything the intro, the follow-up and the answer to a reply each wait for the recruiter; an edited answer is what goes", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { sequence: INTRO_AND_FOLLOW_UP });

    await openAs(page, account, `/searches/${search.id}?view=plan`);
    const plan = planCard(page, search.title);
    const autonomy = plan.getByRole("region", { name: "Autonomy", exact: true });
    await autonomy.getByRole("button", { name: "Edit autonomy" }).click();
    await autonomy.getByRole("radio", { name: /Review everything/ }).click();
    await autonomy.getByRole("button", { name: "Save" }).click();
    await expect(autonomy).toContainText("Review everything");
    await expect
        .poll(async () => (await searchOf(request, account, search.id)).rules.autonomy)
        .toBe("everything");
    await plan.getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);

    // The person waits, and is approved from Needs you.
    const [person] = await waitForDecisions(request, account, "person", 1, { search: search.id });
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);
    await page.goto("/needs?tab=people");
    await personCard(page, name).getByRole("button", { name: "Approve", exact: true }).click();
    await expect(personCard(page, name).getByRole("status")).toHaveText(`Approved ${name}.`);

    // The intro waits for approval, then goes.
    await waitForDecisions(request, account, "message", 1, { candidate });
    await page.goto("/needs?tab=drafts");
    const intro = draftCard(page, name);
    await expect(intro).toContainText(`Intro email to ${name}`);
    await expect(intro.getByTestId("draft-status")).toHaveText("Waiting for your approval");
    await intro.getByRole("button", { name: "Approve and send" }).click();
    await waitForSent(request, account, candidate);

    // The follow-up is drafted on its day (18 seconds after the intro) and waits too.
    await waitForDecisions(request, account, "message", 1, { candidate }, 45_000);
    await page.reload();
    const followUp = draftCard(page, name);
    await expect(followUp).toContainText(`Follow-up email to ${name}`);
    await expect(followUp.getByTestId("draft-status")).toHaveText("Waiting for your approval");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        waitsOnRecruiter,
        30_000,
        "the follow-up waiting for the recruiter",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(1);

    // A question the brief answers would be answered alone under Approve intros; here the answer
    // waits as a reply decision, and the waiting follow-up is dropped.
    await deliver(request, account, candidate, "Thanks for writing. Where is the role based?");
    await waitForDecisions(request, account, "reply", 1, { candidate });
    await eventually(
        async () =>
            (await openDecisions(request, account, { kind: "message" })).filter(
                (d) => d.candidate_id === candidate,
            ),
        (open) => open.length === 0,
        20_000,
        "the follow-up dropped",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(1);

    await page.goto("/needs?tab=replies");
    const card = replyCard(page, name);
    await expect(card).toContainText("Where is the role based?");
    const answer = card.getByRole("group", { name: "Parley's answer" });
    await expect(answer).toContainText("role is based in");
    await card.getByRole("button", { name: "Edit", exact: true }).click();
    await card
        .getByRole("form", { name: "Edit answer" })
        .getByLabel("Answer")
        .fill(
            "It's based in Vancouver, and remote in Canada works too. Happy to share more on a call.",
        );
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card.getByRole("status")).toHaveText("Your changes are saved.");
    await expect(card.getByTestId("reply-answer")).toContainText("remote in Canada works too");
    await card.getByRole("button", { name: "Send answer" }).click();

    const [sent] = await waitForSent(request, account, candidate, 2);
    expect(must(sent).text).toContain("remote in Canada works too");
    expect(must(sent).text).not.toContain("role is based in");
    await expect
        .poll(
            async () =>
                (await openDecisions(request, account)).filter((d) => d.candidate_id === candidate)
                    .length,
        )
        .toBe(0);
});

test("switching a search to Autopilot sends the intros waiting for approval, and a pause still holds one", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const people = await sourced(request, account, search.id, 2);
    const [going, held] = people.map((d) => ({
        id: d.id,
        name: d.person_name,
        candidate: must(d.candidate_id),
    }));
    for (const p of [must(going), must(held)]) {
        await resolve(request, account, p.id, "approve");
        await waitForDecisions(request, account, "message", 1, { candidate: p.candidate });
    }

    await openAs(page, account, `/people?candidate=${must(held).candidate}`);
    const sheet = personSheet(page);
    await sheet.getByRole("button", { name: "Pause" }).click();
    await expect(sheet.getByRole("status")).toHaveText(
        `Paused. Nothing goes to ${must(held).name} until you resume.`,
    );
    await page.keyboard.press("Escape");

    await page.goto(`/searches/${search.id}?view=plan`);
    const autonomy = planCard(page, search.title).getByRole("region", {
        name: "Autonomy",
        exact: true,
    });
    await autonomy.getByRole("button", { name: "Edit autonomy" }).click();
    await autonomy.getByRole("radio", { name: /Autopilot/ }).click();
    await autonomy.getByRole("button", { name: "Save" }).click();
    await expect(autonomy).toContainText("Autopilot");

    // Neither intro waits for the recruiter any more; the one to the person not paused goes.
    await expect
        .poll(
            async () =>
                (await openDecisions(request, account, { kind: "message" })).filter((d) =>
                    [must(going).candidate, must(held).candidate].includes(d.candidate_id ?? ""),
                ).length,
        )
        .toBe(0);
    await waitForSent(request, account, must(going).candidate, 1, 30_000);
    await waitForCandidate(
        request,
        account,
        search.id,
        must(held).candidate,
        (r) => r.next_step?.label === "Paused",
        30_000,
        "the released intro held by the pause",
    );
    await holds(
        () => sentTo(request, account, must(held).candidate),
        (rows) => rows.length === 0,
        Date.now() + 6_000,
        "nothing sent to the paused person",
    );
});
