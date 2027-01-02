import { describe, expect, it } from "vitest";

import {
    billingLine,
    billingNote,
    billingReturn,
    refundLine,
    trialDaysLeft,
    type Billing,
} from "./billing";

const NOW = new Date("2027-01-24T15:00:00Z");
const TZ = "America/Toronto";

function billing(change: Partial<Billing> = {}): Billing {
    return {
        plan: "trial",
        trial_ends_at: "2027-02-02T15:00:00Z",
        paid_until: null,
        cancels_at: null,
        payment_failed: false,
        first_payment_due: false,
        last_refund: null,
        ...change,
    };
}

describe("billingLine", () => {
    it("counts the trial's days and offers both plans", () => {
        const line = billingLine(billing(), TZ, NOW);
        expect(line.title).toBe("Trial, 9 days left");
        expect(line.detail).toContain("Feb 2");
        expect(line.canChoose).toBe(true);
        expect(line.canManage).toBe(false);
        const last = billingLine(billing({ trial_ends_at: "2027-01-25T02:00:00Z" }), TZ, NOW);
        expect(last.title).toBe("Trial, last day");
        expect(last.tone).toBe("note");
    });

    it("says when a plan renews, when it cancels and when a payment failed", () => {
        const paid = billing({ plan: "monthly", paid_until: "2027-02-02T15:00:00Z" });
        expect(billingLine(paid, TZ, NOW).title).toBe("Monthly, renews Feb 2");
        expect(billingLine(paid, TZ, NOW).canManage).toBe(true);
        expect(billingLine({ ...paid, first_payment_due: true }, TZ, NOW).title).toBe(
            "Monthly, first payment Feb 2",
        );
        expect(
            billingLine({ ...paid, plan: "annual", paid_until: "2028-01-24T15:00:00Z" }, TZ, NOW)
                .title,
        ).toBe("Annual, renews Jan 24, 2028");
        expect(billingLine({ ...paid, cancels_at: "2027-02-02T15:00:00Z" }, TZ, NOW).title).toBe(
            "Cancels Feb 2",
        );
        const failed = billingLine({ ...paid, payment_failed: true }, TZ, NOW);
        expect(failed.title).toBe("Payment failed: update your card");
        expect(failed.tone).toBe("bad");
    });

    it("tells an ended trial from an ended plan, and offers a plan for both", () => {
        const trial = billingLine(billing({ plan: "ended" }), TZ, NOW);
        expect(trial.title).toBe("Your trial has ended");
        expect(trial.canChoose).toBe(true);
        const plan = billingLine(
            billing({ plan: "ended", paid_until: "2027-01-20T15:00:00Z" }),
            TZ,
            NOW,
        );
        expect(plan.title).toBe("Your plan has ended");
    });
});

describe("billingNote", () => {
    it("stays quiet until the trial's last days, then says so, and says when it ended", () => {
        expect(billingNote(billing(), NOW)).toBeNull();
        expect(billingNote(billing({ trial_ends_at: "2027-01-27T12:00:00Z" }), NOW)).toBe(
            "Your trial ends in 3 days.",
        );
        expect(billingNote(billing({ trial_ends_at: "2027-01-24T20:00:00Z" }), NOW)).toBe(
            "Your trial ends in less than a day.",
        );
        expect(billingNote(billing({ plan: "ended" }), NOW)).toBe(
            "Your trial has ended, so your searches are paused and nothing is sent.",
        );
        expect(
            billingNote(billing({ plan: "monthly", paid_until: "2027-02-02T15:00:00Z" }), NOW),
        ).toBeNull();
    });
});

describe("trialDaysLeft and billingReturn", () => {
    it("counts a part day as a day and reads only the known returns", () => {
        expect(trialDaysLeft(billing({ trial_ends_at: "2027-01-24T14:00:00Z" }), NOW)).toBe(0);
        expect(trialDaysLeft(billing({ trial_ends_at: "2027-01-24T16:00:00Z" }), NOW)).toBe(1);
        expect(billingReturn(new URLSearchParams("billing=done"))).toBe("done");
        expect(billingReturn(new URLSearchParams("billing=other"))).toBeNull();
    });
});

describe("refundLine", () => {
    it("shows the last refund in dollars, with cents only when there are some", () => {
        expect(refundLine(billing(), TZ, NOW)).toBeNull();
        const at = "2027-01-20T15:00:00Z";
        expect(refundLine(billing({ last_refund: { amount: 9900, at } }), TZ, NOW)).toBe(
            "Refunded $99 on Jan 20.",
        );
        expect(refundLine(billing({ last_refund: { amount: 4950, at } }), TZ, NOW)).toBe(
            "Refunded $49.50 on Jan 20.",
        );
    });
});
