import {
    expect,
    test,
    INTRO_AND_FOLLOW_UP,
    apiAs,
    ok,
    candidateRow,
    contactedCandidate,
    deliver,
    eventually,
    openAs,
    personSheet,
    sentTo,
    type InboxKind,
    finished,
    waitForCandidate,
} from "./helpers";

/* A bounce or a spam complaint about an email Parley sent: the fake Gmail drops a delivery
   report or an abuse report into the recruiter's mailbox (POST /api/dev/gmail/inbox), the
   mailbox is read, and app/mail.py's record_bounce puts the person on the never-contact list.
   That declines them and stops their follow-ups. The recruiter sees why on Ground rules' Never
   contact and on the person sheet. A bounce is matched even when Gmail files it off the
   thread and only its References header names the email. */

const CASES: {
    kind: Extract<InboxKind, "bounce" | "complaint">;
    reason: string;
    label: string;
    line: string;
}[] = [
    {
        kind: "bounce",
        reason: "bounced",
        label: "Bounced",
        line: "Their address bounced. Parley won't email them again.",
    },
    {
        kind: "complaint",
        reason: "complained",
        label: "Marked as spam",
        line: "Marked an email as spam. Parley won't contact them again.",
    },
];

for (const c of CASES) {
    test(`a ${c.kind} puts the person on Never contact as ${c.label}, and the follow-up never goes`, async ({
        page,
        request,
    }) => {
        test.slow();
        const { account, search, candidateId, personId, name } = await contactedCandidate(request, {
            sequence: INTRO_AND_FOLLOW_UP,
        });
        await deliver(request, account, candidateId, "", c.kind);

        const list = await eventually(
            () => ok(apiAs(request, account).GET("/api/never-contact")),
            (rows) => rows.some((n) => n.person_id === personId),
            30_000,
            `the ${c.kind} recorded`,
        );
        expect(list.find((n) => n.person_id === personId)?.reason).toBe(c.reason);
        const row = await candidateRow(request, account, search.id, candidateId);
        expect(row.do_not_contact).toBe(c.reason);
        expect(row.stage).toBe("declined");

        await openAs(page, account, "/rules");
        const never = page.getByRole("region", { name: "Never contact" });
        const entry = never.getByRole("listitem").filter({ hasText: name });
        await expect(entry).toContainText(c.label);

        await page.goto(`/people?candidate=${candidateId}`);
        await expect(personSheet(page).getByTestId("next-step")).toContainText(c.line);

        await waitForCandidate(
            request,
            account,
            search.id,
            candidateId,
            finished,
            30_000,
            "the sequence stopped",
        );
        expect(await sentTo(request, account, candidateId)).toHaveLength(1);
    });
}

test("a bounce Gmail files in a thread of its own, naming the email only in its headers, still puts the person on Never contact", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, personId } = await contactedCandidate(request, {
        sequence: INTRO_AND_FOLLOW_UP,
    });
    // Off Parley's threads, so only the mailbox workflow's own read finds it.
    await deliver(request, account, candidateId, "", "bounce", {
        sync: false,
        thread: false,
        headersOnly: true,
    });
    await eventually(
        () => ok(apiAs(request, account).GET("/api/never-contact")),
        (rows) => rows.some((n) => n.person_id === personId && n.reason === "bounced"),
        60_000,
        "the bounce recorded",
    );
    await openAs(page, account, `/people?candidate=${candidateId}`);
    await expect(personSheet(page).getByTestId("next-step")).toContainText(
        "Their address bounced. Parley won't email them again.",
    );
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        finished,
        30_000,
        "the sequence stopped",
    );
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);
});
