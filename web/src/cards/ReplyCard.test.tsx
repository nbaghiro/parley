import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CardOf, CardOut } from "@/lib/api/conversation";
import { ApiError } from "@/lib/api/http";
import { CardStore } from "@/lib/cards";
import { FIXTURES, fakeAct, fixtureOf } from "@/test/cards";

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

    it("sends with A and edits with E while the card has focus", async () => {
        renderCard(fixture("Reply, with an answer drafted"));
        const card = screen.getByRole("region", { name: TITLE });
        fireEvent.keyDown(card, { key: "e" });
        expect(screen.getByRole("form", { name: "Edit answer" })).toBeTruthy();
        fireEvent.keyDown(screen.getByLabelText("Answer"), { key: "Escape" });
        expect(screen.queryByRole("form", { name: "Edit answer" })).toBeNull();
        fireEvent.keyDown(card, { key: "a" });
        await waitFor(() => {
            expect(screen.getByTestId("reply-status").textContent).toMatch(
                /^Approved\. Sends today /,
            );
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
