/* Billing (.docs/billing.md): the 14-day trial, then a monthly or annual plan through Stripe.
   Choosing a plan goes to Stripe Checkout, and Manage billing to Stripe's Customer Portal; both
   come back to Settings with `?billing=` saying how. Stripe tells the API what changed through
   webhooks, which can land a moment after the browser is back, so Settings reads the account
   again until the plan shows. */

import { api, type Schema } from "./client";
import { consentUrl } from "./gmail";
import { unwrap } from "./http";

export type Billing = Schema<"BillingOut">;
export type PaidPlan = Schema<"CheckoutRequest">["plan"];

export const BILLING_PARAM = "billing";
/** The trial note shows in the shell from this many days before the trial ends. */
export const TRIAL_NOTE_DAYS = 3;

const DAY = 24 * 60 * 60 * 1000;

function go(url: string): void {
    window.location.assign(url);
}

function leaveFor(url: string, goTo: (url: string) => void): void {
    const safe = consentUrl(url);
    if (!safe) throw new Error("Stripe's page couldn't be opened.");
    goTo(safe);
}

/** Sends the browser to Stripe Checkout for `plan`. */
export async function choosePlan(plan: PaidPlan, goTo = go): Promise<void> {
    const { url } = await unwrap(api.POST("/api/billing/checkout", { body: { plan } }));
    leaveFor(url, goTo);
}

/** Sends the browser to Stripe's Customer Portal. */
export async function manageBilling(goTo = go): Promise<void> {
    const { url } = await unwrap(api.POST("/api/billing/portal"));
    leaveFor(url, goTo);
}

/** Whole days left in the trial, counting a part day as one; 0 once it has ended. */
export function trialDaysLeft(billing: Billing, now: Date = new Date()): number {
    const left = Date.parse(billing.trial_ends_at) - now.getTime();
    return left <= 0 ? 0 : Math.ceil(left / DAY);
}

/** "Feb 2", with the year when it isn't this year's, in the recruiter's time zone. */
export function shortDate(iso: string, tz: string, now: Date = new Date()): string {
    const at = new Date(iso);
    const year = (d: Date) => d.toLocaleDateString("en-US", { year: "numeric", timeZone: tz });
    return at.toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        ...(year(at) === year(now) ? {} : { year: "numeric" }),
        timeZone: tz,
    });
}

const PLAN_WORDS = { monthly: "Monthly", annual: "Annual" } as const;

export interface BillingLine {
    /** The state in a few words: "Trial, 9 days left", "Monthly, renews Feb 2". */
    title: string;
    /** What it means and what to do next. */
    detail: string;
    tone: "good" | "note" | "bad";
    /** Choose monthly and annual are offered. */
    canChoose: boolean;
    /** Manage billing is offered. */
    canManage: boolean;
}

export function billingLine(billing: Billing, tz: string, now: Date = new Date()): BillingLine {
    const date = (iso: string) => shortDate(iso, tz, now);
    if (billing.plan === "trial") {
        const days = trialDaysLeft(billing, now);
        return {
            title: days <= 1 ? "Trial, last day" : `Trial, ${String(days)} days left`,
            detail:
                days > 2
                    ? `Your trial ends ${date(billing.trial_ends_at)}. If you choose a plan now, the first payment is taken when the trial ends.`
                    : `Your trial ends ${date(billing.trial_ends_at)}. Choose a plan to keep your searches running.`,
            tone: days <= TRIAL_NOTE_DAYS ? "note" : "good",
            canChoose: true,
            canManage: false,
        };
    }
    if (billing.plan === "ended") {
        return {
            title: billing.paid_until ? "Your plan has ended" : "Your trial has ended",
            detail: "Your searches are paused and nothing is sent. Choose a plan to carry on where you left off.",
            tone: "bad",
            canChoose: true,
            canManage: billing.paid_until !== null,
        };
    }
    const plan = PLAN_WORDS[billing.plan];
    const until = billing.paid_until ? date(billing.paid_until) : null;
    if (billing.payment_failed) {
        return {
            title: "Payment failed: update your card",
            detail: `Your ${plan.toLowerCase()} plan stays on while Stripe tries the payment again. Manage billing to update your card.`,
            tone: "bad",
            canChoose: false,
            canManage: true,
        };
    }
    if (billing.cancels_at) {
        return {
            title: `Cancels ${date(billing.cancels_at)}`,
            detail: `Your ${plan.toLowerCase()} plan stays on until then, and you won't be charged again.`,
            tone: "note",
            canChoose: false,
            canManage: true,
        };
    }
    return {
        title: billing.first_payment_due
            ? `${plan}, first payment ${until ?? ""}`.trim()
            : `${plan}, renews ${until ?? ""}`.trim(),
        detail: billing.first_payment_due
            ? "Your plan starts when the trial ends. Stripe emails a receipt for each payment."
            : "Stripe emails a receipt for each payment. Manage billing to change your card, switch plans or cancel.",
        tone: "good",
        canChoose: false,
        canManage: true,
    };
}

/** "$99", or "$49.50" when there are cents. */
export function dollars(cents: number): string {
    return cents % 100 === 0 ? `$${String(cents / 100)}` : `$${(cents / 100).toFixed(2)}`;
}

/** The most recent refund of a payment for the plan, in a line: "Refunded $99 on Feb 2." */
export function refundLine(billing: Billing, tz: string, now: Date = new Date()): string | null {
    const refund = billing.last_refund;
    if (!refund) return null;
    return `Refunded ${dollars(refund.amount)} on ${shortDate(refund.at, tz, now)}.`;
}

/** What the shell says about billing above every screen, if anything. */
export function billingNote(billing: Billing, now: Date = new Date()): string | null {
    if (billing.plan === "ended")
        return billing.paid_until
            ? "Your plan has ended, so your searches are paused and nothing is sent."
            : "Your trial has ended, so your searches are paused and nothing is sent.";
    if (billing.plan !== "trial") return billing.payment_failed ? "A payment failed." : null;
    const days = trialDaysLeft(billing, now);
    if (days > TRIAL_NOTE_DAYS) return null;
    return days <= 1
        ? "Your trial ends in less than a day."
        : `Your trial ends in ${String(days)} days.`;
}

/** How the trip to Stripe ended, from `?billing=`: paid, gone back, or back from the portal. */
export function billingReturn(search: URLSearchParams): "done" | "cancelled" | "portal" | null {
    const value = search.get(BILLING_PARAM);
    return value === "done" || value === "cancelled" || value === "portal" ? value : null;
}
