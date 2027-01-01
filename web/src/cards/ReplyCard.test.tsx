import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CardOf, CardOut } from "@/lib/api/conversation";
import { ApiError } from "@/lib/api/http";
import { CardStore } from "@/lib/cards";
import { FIXTURES, fakeAct, fixtureOf } from "@/test/cards";
import { must } from "@/test/must";

import { CardView, ThreadCard } from "./registry";

afterEach(cleanup);

function fixture(title: string): CardOut {
    const found = FIXTURES.find((f) => f.title === title);
    if (!found) throw new Error(title);
    return found.card;
}

function renderCard(
    initial: CardOut,
    actor?: (verb: string, args: Record<string, unknown>) => Promise<CardOut>,
) {
    let card = initial;
    const act = vi.fn(async (verb: string, args: Record<string, unknown> = {}) => {
        card = actor ? await actor(verb, args) : fakeAct(card, verb, args);
        view.rerender(<CardView card={card} act={act} />);
        return card;
    });
    const view = render(<CardView card={card} act={act} />);
    return { act };
}

const TITLE = "Fatima Haddad replied";

describe("ReplyCard", () => {
    it("shows the reply, the intent, what Parley read and its answer, in amber", () => {
        renderCard(fixture("Reply, with an answer drafted"));
        const card = screen.getByRole("region", { name: TITLE });
        expect(card.getAttribute("data-need")).toBe("true");
        expect(within(card).getByText("Question")).toBeTruthy();
        expect(within(card).getByTestId("reply-body").textContent).toContain(
            "what on-call looks like",
        );
        expect(within(card).getByText(/Parley answered from the brief/)).toBeTruthy();
        expect(within(card).getByTestId("reply-answer").textContent).toContain("one-week rotation");
        expect(within(card).getByTestId("reply-status").textContent).toBe(
            "Parley stopped the follow-ups to Fatima. The answer waits for you.",
        );
        fireEvent.click(within(card).getByRole("button", { name: "Open timeline" }));
        expect(window.location.search).toBe("?candidate=fixture-fatima");
    });

    it("sends the answer, then says when it goes and drops the amber", async () => {
        renderCard(fixture("Reply, with an answer drafted"));
        fireEvent.click(screen.getByRole("button", { name: "Send answer" }));
        const card = screen.getByRole("region", { name: TITLE });
        await waitFor(() => {
            expect(within(card).getByTestId("reply-status").textContent).toMatch(
                /^Approved\. Sends at /,
            );
        });
        expect(card.getAttribute("data-need")).toBeNull();
        expect(within(card).queryByRole("button", { name: "Take over" })).toBeNull();
    });

    it("sends with A and edits with E while the card has focus", async () => {
        renderCard(fixture("Reply, with an answer drafted"));
        const card = screen.getByRole("region", { name: TITLE });
        fireEvent.keyDown(card, { key: "e" });
        expect(screen.getByRole("form", { name: "Edit answer" })).toBeTruthy();
        fireEvent.keyDown(screen.getByLabelText("Answer"), { key: "Escape" });
        expect(screen.queryByRole("form", { name: "Edit answer" })).toBeNull();
        fireEvent.keyDown(card, { key: "a" });
        await waitFor(() => {
            expect(screen.getByTestId("reply-status").textContent).toMatch(/^Approved\. Sends at /);
        });
    });

    it("edits the answer, checks it, and saves only what changed", async () => {
        const { act } = renderCard(fixture("Reply, with an answer drafted"));
        fireEvent.click(screen.getByRole("button", { name: "Edit" }));
        fireEvent.change(screen.getByLabelText("Answer"), { target: { value: "   " } });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect(screen.getByRole("alert").textContent).toMatch(/The answer is empty/);
        expect(act).not.toHaveBeenCalled();
        fireEvent.change(screen.getByLabelText("Answer"), { target: { value: "Shorter answer." } });
        fireEvent.keyDown(screen.getByLabelText("Answer"), { key: "Enter", ctrlKey: true });
        expect(await screen.findByText("Your changes are saved.")).toBeTruthy();
        expect(screen.getByTestId("reply-answer").textContent).toBe("Shorter answer.");
    });

    it("asks before taking over, then says Parley stepped back", async () => {
        const { act } = renderCard(fixture("Reply, with an answer drafted"));
        fireEvent.click(screen.getByRole("button", { name: "Take over" }));
        expect(screen.getByText(/Take over from Parley\?/)).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Keep Parley on it" }));
        expect(act).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole("button", { name: "Take over" }));
        fireEvent.click(must(screen.getAllByRole("button", { name: "Take over" }).at(-1)));
        expect(await screen.findByText("Fatima is handed to you.")).toBeTruthy();
        expect(screen.getByTestId("reply-status").textContent).toMatch(/^You took over\./);
    });

    it("marks a reply not now", async () => {
        renderCard(fixture("Reply, no answer drafted"));
        const card = screen.getByRole("region", { name: "Hannah Lee replied" });
        expect(within(card).getByTestId("reply-status").textContent).toMatch(
            /^Parley didn't draft an answer\./,
        );
        expect(within(card).queryByRole("button", { name: "Send answer" })).toBeNull();
        fireEvent.click(within(card).getByRole("button", { name: "Not now" }));
        await waitFor(() => {
            expect(within(card).getByTestId("reply-status").textContent).toBe(
                "Marked not now. Parley won't follow up with Hannah.",
            );
        });
    });

    it("shows the API's error and keeps the card as it was", async () => {
        renderCard(fixture("Reply, with an answer drafted"), () =>
            Promise.reject(
                new ApiError(409, { code: "action_refused", message: "Gmail isn't connected." }),
            ),
        );
        fireEvent.click(screen.getByRole("button", { name: "Send answer" }));
        expect((await screen.findByRole("alert")).textContent).toBeTruthy();
        expect(screen.getByRole("button", { name: "Send answer" })).toBeTruthy();
    });

    it("has no actions while Parley is still reading the reply", () => {
        const reading: CardOut = {
            ...fixtureOf("Reply, with an answer drafted", "reply"),
            state: "reading",
            intent: null,
            summary: "",
            answer: null,
            decision_id: null,
        };
        renderCard(reading);
        const card = screen.getByRole("region", { name: TITLE });
        expect(card.getAttribute("data-need")).toBeNull();
        expect(
            within(card)
                .queryAllByRole("button")
                .filter((b) => b.textContent !== "Open timeline"),
        ).toHaveLength(0);
        expect(within(card).getByTestId("reply-status").textContent).toBe(
            "Parley is reading Fatima's reply.",
        );
    });

    it("has no actions once answered or opted out", () => {
        const actions = (card: HTMLElement) =>
            within(card)
                .queryAllByRole("button")
                .filter((b) => b.textContent !== "Open timeline");
        renderCard(fixture("Reply, answered"));
        let card = screen.getByRole("region", { name: TITLE });
        expect(actions(card)).toHaveLength(0);
        expect(within(card).getByTestId("reply-status").textContent).toMatch(/^Answer sent/);
        cleanup();
        renderCard(fixture("Reply, opted out"));
        card = screen.getByRole("region", { name: TITLE });
        expect(within(card).getByText("Opted out")).toBeTruthy();
        expect(actions(card)).toHaveLength(0);
    });
});

describe("ReplyCard, no answer drafted", () => {
    it("lets the recruiter write one when the API allows it", async () => {
        const card = {
            ...fixtureOf("Reply, no answer drafted", "reply"),
            can_edit_answer: true,
            can_send_answer: false,
        };
        renderCard(card, (_verb, args) =>
            Promise.resolve({
                ...card,
                answer: {
                    message_id: "a9",
                    channel: "email",
                    subject: "",
                    body: String(args.body),
                    status: "draft",
                    due_at: null,
                    sent_at: null,
                    from: null,
                    held: null,
                },
                can_send_answer: true,
            }),
        );
        expect(screen.getByTestId("reply-status").textContent).toMatch(
            /^Parley didn't draft an answer\./,
        );
        fireEvent.click(screen.getByRole("button", { name: "Write answer" }));
        fireEvent.change(screen.getByLabelText("Answer"), {
            target: { value: "Happy to share the range on a call." },
        });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect(await screen.findByRole("button", { name: "Send answer" })).toBeTruthy();
    });
});

describe("a reply Parley is still reading", () => {
    afterEach(() => {
        vi.useRealTimers();
    });

    it("reads the card again until the reading lands, then offers the actions", async () => {
        vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
        const open = fixture("Reply, with an answer drafted");
        if (open.type !== "reply") throw new Error(open.type);
        const reading: CardOf<"reply"> = {
            ...open,
            state: "reading",
            intent: null,
            summary: "",
            answer: null,
            can_send_answer: false,
            can_edit_answer: false,
            can_take_over: false,
            can_not_now: false,
        };
        let landed = false;
        const load = vi.fn(() => Promise.resolve([landed ? open : reading]));
        render(<ThreadCard type="reply" cardRef={open.ref} store={new CardStore(load)} />);
        expect(await screen.findByText(/Parley is reading Fatima's reply/)).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Take over" })).toBeNull();
        landed = true;
        vi.advanceTimersByTime(5000);
        expect(await screen.findByRole("button", { name: "Take over" })).toBeTruthy();
        const reads = load.mock.calls.length;
        vi.advanceTimersByTime(20000);
        expect(load.mock.calls.length).toBe(reads);
    });
});
