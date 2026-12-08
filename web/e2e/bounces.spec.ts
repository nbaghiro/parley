import { expect, test } from "@playwright/test";

import {
  INTRO_AND_FOLLOW_UP,
  apiGet,
  candidateRow,
  contactedCandidate,
  deliver,
  eventually,
  openAs,
  personSheet,
  sentTo,
  type InboxKind,
} from "./helpers";

/* A bounce or a spam complaint about an email Parley sent: the fake Gmail drops a delivery
   report or an abuse report into the recruiter's mailbox (POST /api/dev/gmail/inbox), the
   mailbox is read, and app/mail.py's record_bounce puts the person on the never-contact list.
   That declines them and stops their follow-ups. The recruiter sees why on Ground rules' Never
   contact and on the person sheet. */

type NeverContact = { person_id: string; reason: string };

const CASES: { kind: Extract<InboxKind, "bounce" | "complaint">; reason: string; label: string; line: string }[] = [
  { kind: "bounce", reason: "bounced", label: "Bounced", line: "Their address bounced. Parley won't email them again." },
  { kind: "complaint", reason: "complained", label: "Marked as spam", line: "Marked an email as spam. Parley won't contact them again." },
];

for (const c of CASES) {
  test(`a ${c.kind} puts the person on Never contact as ${c.label}, and the follow-up never goes`, async ({ page, request }) => {
    test.slow();
    const { account, search, candidateId, personId, name } = await contactedCandidate(request, { sequence: INTRO_AND_FOLLOW_UP });
    await deliver(request, account, candidateId, "", c.kind);

    const list = await eventually(
      () => apiGet<NeverContact[]>(request, account, "/api/never-contact"),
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

    // The follow-up was due 18 seconds after the intro; well past it, only the intro went.
    await page.waitForTimeout(24_000);
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);
  });
}
