import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CardOut } from "@/lib/api/conversation";
import { ApiError, setFetcher } from "@/lib/api/http";
import { FIXTURES, fakeAct } from "@/test/cards";

import { CardView } from "./registry";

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

const INTRO = "Intro email to Maya Okafor";

describe("DraftCard, email", () => {
    it("shows who it's to, where it sends from, the subject and the message, in amber", () => {
        renderCard(fixture("Draft, intro email"));
        const card = screen.getByRole("region", { name: INTRO });
        expect(card.getAttribute("data-need")).toBe("true");
        expect(within(card).getByText("from sam.patel@example.com")).toBeTruthy();
        expect(within(card).getByText("To maya.okafor@lumenpay.example")).toBeTruthy();
        expect(within(card).getByText("Ledger work at Northwind")).toBeTruthy();
        expect(within(card).getByTestId("draft-body").textContent).toContain(
            "Would you be open to a 20-minute call next week?",
        );
        expect(within(card).getByText("92 fit")).toBeTruthy();
        expect(within(card).getByTestId("draft-status").textContent).toContain(
            "Waiting for your approval",
        );
    });

    it("approves, then says when it sends and drops the amber", async () => {
        renderCard(fixture("Draft, intro email"));
        fireEvent.click(screen.getByRole("button", { name: "Approve and send" }));
        const card = screen.getByRole("region", { name: INTRO });
        await waitFor(() => {
            expect(within(card).getByTestId("draft-status").textContent).toMatch(
                /^Approved\. Sends at /,
            );
        });
        expect(card.getAttribute("data-need")).toBeNull();
        expect(within(card).queryByRole("button", { name: "Approve and send" })).toBeNull();
        // It can be cancelled during the grace period, which puts it back to a draft.
        fireEvent.click(within(card).getByRole("button", { name: "Cancel send" }));
        await waitFor(() => {
            expect(
                within(screen.getByRole("region", { name: INTRO })).getByRole("button", {
                    name: "Approve and send",
                }),
            ).toBeTruthy();
        });
    });

    it("approves with A and opens the editor with E while the card has focus", async () => {
        renderCard(fixture("Draft, intro email"));
        const card = screen.getByRole("region", { name: INTRO });
        fireEvent.keyDown(card, { key: "e" });
        expect(screen.getByRole("form", { name: "Edit draft" })).toBeTruthy();
        fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Escape" });
        expect(screen.queryByRole("form", { name: "Edit draft" })).toBeNull();
        // The button opens it again after a cancel.
        fireEvent.click(screen.getByRole("button", { name: "Edit" }));
        expect(screen.getByLabelText("Subject")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
        fireEvent.keyDown(card, { key: "a" });
        await waitFor(() => {
            expect(screen.getByTestId("draft-status").textContent).toMatch(/^Approved\. Sends at /);
        });
    });

    it("edits the subject and message, checks them, and saves with Ctrl+Enter", async () => {
        const { act } = renderCard(fixture("Draft, intro email"));
        fireEvent.click(screen.getByRole("button", { name: "Edit" }));
        fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "  " } });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect(screen.getByRole("alert").textContent).toBe("Add a subject line.");
        expect(act).not.toHaveBeenCalled();

        fireEvent.change(screen.getByLabelText("Subject"), {
            target: { value: "Payments at Northwind" },
        });
        fireEvent.change(screen.getByLabelText("Message"), {
            target: { value: "Hi Maya, a shorter note." },
        });
        fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter", ctrlKey: true });
        await waitFor(() => {
            expect(screen.queryByRole("form", { name: "Edit draft" })).toBeNull();
        });
        expect(screen.getByText("Payments at Northwind")).toBeTruthy();
        expect(screen.getByRole("status").textContent).toBe("Your changes are saved.");
    });

    it("closes the editor without a request when nothing changed", () => {
        const { act } = renderCard(fixture("Draft, intro email"));
        fireEvent.click(screen.getByRole("button", { name: "Edit" }));
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect(screen.queryByRole("form", { name: "Edit draft" })).toBeNull();
        expect(act).not.toHaveBeenCalled();
    });

    it("asks before discarding, and Keep it backs out", async () => {
        const { act } = renderCard(fixture("Draft, intro email"));
        fireEvent.click(screen.getByRole("button", { name: "Discard" }));
        expect(
            screen.getByText(
                "Discard this intro? Nothing will be sent, and Maya Okafor moves to Skipped.",
            ),
        ).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
        expect(act).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole("button", { name: "Discard" }));
        fireEvent.click(screen.getByRole("button", { name: "Discard" }));
        await waitFor(() => {
            expect(screen.getByTestId("draft-status").textContent).toBe(
                "Discarded. Nothing was sent.",
            );
        });
        expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    });

    it("shows the API's reason when approval is refused", async () => {
        renderCard(fixture("Draft, intro email"), () =>
            Promise.reject(
                new ApiError(409, {
                    code: "action_refused",
                    message: "Maya Okafor is on your never contact list",
                }),
            ),
        );
        fireEvent.click(screen.getByRole("button", { name: "Approve and send" }));
        expect((await screen.findByRole("alert")).textContent).toBe(
            "Maya Okafor is on your never contact list.",
        );
        expect(screen.getByRole("button", { name: "Approve and send" })).toBeTruthy();
    });

    it("holds Approve and points to Settings while Gmail isn't connected", () => {
        renderCard(fixture("Draft, Gmail not connected"));
        expect(
            screen.getByRole<HTMLButtonElement>("button", { name: "Approve and send" }).disabled,
        ).toBe(true);
        expect(screen.getByText("Gmail not connected")).toBeTruthy();
        expect(screen.getByRole("link", { name: "Open Settings" }).getAttribute("href")).toBe(
            "/settings",
        );
    });

    it("shows a sent message with no actions", () => {
        renderCard(fixture("Draft, sent"));
        const card = screen.getByRole("region", { name: INTRO });
        expect(within(card).queryAllByRole("button")).toHaveLength(0);
        expect(within(card).getByTestId("draft-status").textContent).toMatch(/^Sent /);
    });
});

describe("DraftCard, LinkedIn", () => {
    const NOTE = "LinkedIn note to Daniel Reyes";

    it("has no approve: the recruiter copies the note, sends it on LinkedIn and marks it sent", async () => {
        const open = vi.spyOn(window, "open").mockReturnValue(null);
        const writeText = vi.fn().mockResolvedValue(undefined);
        vi.stubGlobal("navigator", { clipboard: { writeText } });
        renderCard(fixture("Draft, LinkedIn note"));
        const card = screen.getByRole("region", { name: NOTE });
        expect(within(card).queryByRole("button", { name: "Approve and send" })).toBeNull();
        expect(within(card).getByText("you send it on LinkedIn")).toBeTruthy();

        fireEvent.click(within(card).getByRole("button", { name: "Copy and open LinkedIn" }));
        expect(open).toHaveBeenCalledWith(
            "https://www.linkedin.com/in/daniel-reyes-fixture",
            "_blank",
            "noopener,noreferrer",
        );
        expect((await screen.findByRole("status")).textContent).toBe(
            "The note is copied. Paste it into LinkedIn, send it, then mark it sent here.",
        );
        expect(writeText).toHaveBeenCalledWith(expect.stringContaining("Hi Daniel"));

        fireEvent.click(within(card).getByRole("button", { name: "I sent it" }));
        await waitFor(() => {
            expect(screen.getByRole("status").textContent).toBe(
                "Marked sent. Daniel Reyes is now contacted.",
            );
        });
        expect(
            within(screen.getByRole("region", { name: NOTE })).queryByRole("button", {
                name: "I sent it",
            }),
        ).toBeNull();
    });

    it("says so when the clipboard refuses", async () => {
        vi.spyOn(window, "open").mockReturnValue(null);
        vi.stubGlobal("navigator", {
            clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) },
        });
        renderCard(fixture("Draft, LinkedIn note"));
        fireEvent.click(screen.getByRole("button", { name: "Copy and open LinkedIn" }));
        expect((await screen.findByRole("alert")).textContent).toContain(
            "The note couldn't be copied.",
        );
    });

    it("counts the note against LinkedIn's limit while editing", () => {
        const { act } = renderCard(fixture("Draft, LinkedIn note"));
        fireEvent.click(screen.getByRole("button", { name: "Edit" }));
        expect(screen.queryByLabelText("Subject")).toBeNull();
        fireEvent.change(screen.getByLabelText("Note"), { target: { value: "x".repeat(305) } });
        expect(screen.getByText("305 of 300")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect(screen.getByRole("alert").textContent).toBe(
            "LinkedIn notes are limited to 300 characters. This one has 305.",
        );
        expect(act).not.toHaveBeenCalled();
    });
});

describe("ConnectionCard, Gmail", () => {
    it("checks the connection, then leaves for Google's consent screen", async () => {
        const restore = setFetcher((request) => {
            expect(new URL(request.url).pathname).toBe("/api/connections/gmail/start");
            return Promise.resolve(
                new Response(
                    JSON.stringify({ url: "https://accounts.google.com/o/oauth2/v2/auth?state=x" }),
                    { status: 200 },
                ),
            );
        });
        const assign = vi.fn();
        vi.stubGlobal("location", {
            assign,
            pathname: "/searches/s1",
            search: "",
            origin: window.location.origin,
        });
        try {
            renderCard(fixture("Connection, Gmail"));
            expect(screen.getByText("Gmail stopped working")).toBeTruthy();
            fireEvent.click(screen.getByRole("button", { name: "Reconnect Gmail" }));
            await waitFor(() => {
                expect(assign).toHaveBeenCalledWith(
                    "https://accounts.google.com/o/oauth2/v2/auth?state=x",
                );
            });
        } finally {
            restore();
        }
    });

    it("says what went wrong when the connection can't start", async () => {
        const restore = setFetcher(() =>
            Promise.resolve(
                new Response(
                    JSON.stringify({
                        detail: {
                            code: "gmail_unavailable",
                            message: "Gmail isn't set up on this server",
                        },
                    }),
                    { status: 503 },
                ),
            ),
        );
        try {
            renderCard(fixture("Connection, Gmail"));
            fireEvent.click(screen.getByRole("button", { name: "Reconnect Gmail" }));
            expect((await screen.findByRole("alert")).textContent).toBe(
                "Gmail can't be connected on this server yet. Ask whoever runs Parley to set it up.",
            );
            expect(
                screen.getByRole<HTMLButtonElement>("button", { name: "Reconnect Gmail" }).disabled,
            ).toBe(false);
        } finally {
            restore();
        }
    });
});
