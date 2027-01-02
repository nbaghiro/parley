import {
    expect,
    test,
    apiAs,
    ok,
    expectStatus,
    newAccount,
    openAs,
    openSearchMenu,
    parleyTurns,
    searchOf,
    searchesOf,
    send,
    temporalReachable,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Temporal up but slow to answer. PUT /api/dev/temporal {reachable: false, slow: true} makes every
   start and signal the API sends for this account hang for 30 seconds, or until the account is
   set reachable again, before it's refused, as an RPC to an overloaded Temporal does. A request waits at most two seconds for its sends
   (app.temporal.Bounded) and the rest carry on in the background, so what the recruiter did is
   saved and confirmed straight away. A send that's refused is logged, and the workflows' own
   re-reads of Postgres and the worker's reconcile bring the change through
   (api/tests/workflows/test_resilience.py). */

// Well under the 30 seconds a send hangs for, and over the API's two-second deadline.
const PROMPT = 5_000;

test("while Temporal is slow, Disconnect, Pause and a plan edit in chat still answer within seconds", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    await temporalReachable(request, account, false, true);
    await openAs(page, account, "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await gmail.getByRole("button", { name: "Disconnect" }).click();
    await gmail.getByRole("button", { name: "Disconnect" }).last().click();
    await expect(gmail.getByRole("status")).toHaveText(
        "Gmail is disconnected. Approved emails wait until you connect it again.",
        { timeout: PROMPT },
    );
    const connections = await ok(apiAs(request, account).GET("/api/connections"));
    expect(connections.find((c) => c.provider === "gmail")).toBeUndefined();

    const running = must(
        (await searchesOf(request, account)).find((s) => s.status === "running"),
        "the active account's running search",
    );
    await page.goto(`/searches/${running.id}`);
    await (await openSearchMenu(page)).getByRole("button", { name: "Pause" }).click();
    await expectStatus(page, /^Paused/, { timeout: PROMPT });

    // The rubric change is saved and the search's workflow told; the composer frees once
    // Parley has answered, without waiting on that signal.
    const before = (await searchOf(request, account, running.id)).brief.rubric.value;
    await send(page, "Weight payments more");
    // The answer streams in first; the composer frees once the turn ends, which is after
    // the signal's deadline rather than the 30 seconds the signal hangs for.
    await expect(parleyTurns(page).last()).toContainText("I updated the rubric section", {
        timeout: PROMPT * 2,
    });
    await expect(page.getByRole("button", { name: "Attach a file" })).toBeEnabled({
        timeout: PROMPT,
    });
    expect((await searchOf(request, account, running.id)).brief.rubric.value).not.toEqual(before);
    // Disconnect's and Pause's signals were still hanging in the background when each answer
    // came. The rubric change goes to the same search workflow, so it waits its turn behind
    // Pause. Only this account's sends are slowed, and setting it reachable refuses the ones
    // still hanging at once, so they give their slots back rather than holding them for 30
    // seconds.
    const refused = await temporalReachable(request, account, true);
    expect(refused).toEqual(expect.arrayContaining(["stop", "pause"]));
});
