/* Settings, "Billing": the trial or plan in plain words, Choose monthly and Choose annual (Stripe
   Checkout), and Manage billing (Stripe's Customer Portal) once there's a plan. Back from Stripe,
   the webhooks may land a moment after the browser does, so the account is read again a few
   times until the change shows (lib/api/billing.ts). */

import { useEffect, useState } from "react";

import {
    billingLine,
    billingReturn,
    choosePlan,
    manageBilling,
    refundLine,
    BILLING_PARAM,
    type PaidPlan,
} from "@/lib/api/billing";
import { describeError } from "@/lib/api/http";
import { navigate, useLocation } from "@/lib/router";
import { useMe, useSession } from "@/lib/session";
import { PLAN } from "@/lib/site";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { cx } from "@/ui/cx";

const READS = 8;
const READ_EVERY_MS = 1500;

const TONES = { good: "text-ink", note: "text-hl-ink", bad: "text-bad" } as const;

function withoutBillingParam(href: string): string {
    const url = new URL(href, window.location.origin);
    url.searchParams.delete(BILLING_PARAM);
    return `${url.pathname}${url.search}${url.hash}`;
}

export function Billing() {
    const me = useMe();
    const { refresh } = useSession();
    const location = useLocation();
    const [busy, setBusy] = useState<PaidPlan | "manage" | null>(null);
    const [problem, setProblem] = useState<string | null>(null);
    const [back] = useState(() => billingReturn(location.search));
    const [waiting, setWaiting] = useState(back === "done");

    useEffect(() => {
        if (location.search.has(BILLING_PARAM))
            navigate(withoutBillingParam(location.href), { replace: true });
    }, [location.search, location.href]);

    // Back from Checkout, read the account again until the plan shows; back from the portal,
    // read it twice, since a change made there can land a moment later too.
    useEffect(() => {
        if (back === null || back === "cancelled") return;
        let live = true;
        let reads = 0;
        const enough = back === "done" ? READS : 2;
        const read = () => {
            refresh().then(
                ({ me: fresh }) => {
                    reads += 1;
                    if (!live) return;
                    const plan = fresh?.user.billing.plan;
                    const shows = back === "done" && (plan === "monthly" || plan === "annual");
                    if (shows || reads >= enough) setWaiting(false);
                    else window.setTimeout(read, READ_EVERY_MS);
                },
                () => {
                    if (live) setWaiting(false);
                },
            );
        };
        read();
        return () => {
            live = false;
        };
    }, [back, refresh]);

    const line = billingLine(me.user.billing, me.rules.quiet_hours.tz);
    const refund = refundLine(me.user.billing, me.rules.quiet_hours.tz);

    async function run(what: PaidPlan | "manage") {
        setBusy(what);
        setProblem(null);
        try {
            await (what === "manage" ? manageBilling() : choosePlan(what));
            // The page is leaving for Stripe; the button stays busy until it does.
        } catch (e) {
            setBusy(null);
            setProblem(
                describeError(e, "Stripe's page couldn't be opened. Try again in a minute."),
            );
        }
    }

    return (
        <Card className="mt-0" label="Billing">
            <div className="flex flex-col gap-1 px-4 pt-3.5 pb-3">
                <p
                    className={cx("m-0 text-[15px] font-medium", TONES[line.tone])}
                    data-testid="billing-state"
                >
                    {waiting ? "Setting up your plan…" : line.title}
                </p>
                <p className="m-0 text-[13px] text-mute" data-testid="billing-detail">
                    {waiting
                        ? "Stripe is telling Parley about your plan. This takes a few seconds."
                        : line.detail}
                </p>
                {refund && !waiting ? (
                    <p className="m-0 text-[12.5px] text-faint" data-testid="billing-refund">
                        {refund}
                    </p>
                ) : null}
                {back === "cancelled" && line.canChoose ? (
                    <p className="m-0 text-[12.5px] text-faint" role="status">
                        Nothing was charged.
                    </p>
                ) : null}
            </div>
            <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-2.5">
                {line.canChoose ? (
                    <>
                        <Button
                            size="sm"
                            variant="primary"
                            busy={busy === "monthly"}
                            disabled={busy !== null}
                            onClick={() => {
                                run("monthly").catch(() => undefined);
                            }}
                        >
                            Choose monthly
                        </Button>
                        <Button
                            size="sm"
                            busy={busy === "annual"}
                            disabled={busy !== null}
                            onClick={() => {
                                run("annual").catch(() => undefined);
                            }}
                        >
                            Choose annual
                        </Button>
                        <span className="text-[12.5px] text-faint">
                            ${PLAN.monthly} a month, or ${PLAN.annual} a year, in {PLAN.currency}
                        </span>
                    </>
                ) : null}
                {line.canManage ? (
                    <Button
                        size="sm"
                        className="ml-auto"
                        busy={busy === "manage"}
                        disabled={busy !== null}
                        onClick={() => {
                            run("manage").catch(() => undefined);
                        }}
                    >
                        Manage billing
                    </Button>
                ) : null}
            </div>
            {problem ? (
                <p
                    role="alert"
                    className="m-0 border-t border-line px-4 py-2 text-[12.5px] text-bad"
                >
                    {problem}
                </p>
            ) : null}
        </Card>
    );
}
