import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CardOut } from "@/lib/api/conversation";
import { ApiError } from "@/lib/api/http";
import { FIXTURES, fakeAct, fixtureOf } from "@/test/cards";
import { must } from "@/test/must";

import { CardView } from "./registry";
import { CardEventsContext, CardPlacementContext } from "./types";

afterEach(cleanup);

function fixture(title: string): CardOut {
    const found = FIXTURES.find((f) => f.title === title);
    if (!found) throw new Error(title);
    return found.card;
}

/** Renders a card whose actions go through `fakeAct` (or a given actor) and re-render it. */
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

describe("PlanCard", () => {
    it("shows every section with who set it", () => {
        renderCard(fixture("Plan, draft"));
        const plan = screen.getByRole("region", {
            name: "Plan: Senior Backend Engineer, Payments",
        });
        expect(
            within(plan).getByText("Northwind · Toronto or remote in Canada · Draft"),
        ).toBeTruthy();
        for (const name of [
            "Role",
            "Objective",
            "Who to look for",
            "How I'll score",
            "Fit line",
            "Guidance",
            "Autonomy",
            "In outreach",
            "Sequence",
            "Answers alone",
            "Hand off when",
            "Credits",
        ]) {
            expect(within(plan).getByRole("region", { name })).toBeTruthy();
        }
        const line = within(plan).getByRole("region", { name: "Fit line" });
        expect(line.textContent).toContain("People scoring 80 or above are proposed to you.");
        expect(line.textContent).toContain("You, Nov 27");
        expect(within(plan).getByText("3 steps over 7 days")).toBeTruthy();
        expect(within(plan).getByText("Never mention the salary range.")).toBeTruthy();
        expect(within(plan).getByRole("region", { name: "Autonomy" }).textContent).toContain(
            "Your default",
        );
        expect(within(plan).getByText("Nothing runs until you start it.")).toBeTruthy();
    });

    it("edits a section and sends edit_section with the cleaned value", async () => {
        renderCard(fixture("Plan, draft"));
        fireEvent.click(screen.getByRole("button", { name: "Edit objective" }));
        const box = screen.getByLabelText("What this search should achieve");
        fireEvent.change(box, { target: { value: "  Hire two engineers for payouts.  " } });
        // Other sections can't be opened while one is being edited, and Start waits.
        expect(screen.queryByRole("button", { name: "Edit role" })).toBeNull();
        expect(
            screen.getByRole<HTMLButtonElement>("button", { name: "Start search" }).disabled,
        ).toBe(true);
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        await waitFor(() => {
            expect(screen.queryByRole("form", { name: "Edit objective" })).toBeNull();
        });
        expect(screen.getByText("Hire two engineers for payouts.")).toBeTruthy();
    });

    it("checks a section before saving and says what to fix", () => {
        const { act } = renderCard(fixture("Plan, draft"));
        fireEvent.click(screen.getByRole("button", { name: "Edit fit line" }));
        fireEvent.change(screen.getByLabelText("Propose people scoring at or above"), {
            target: { value: "120" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect(screen.getByRole("alert").textContent).toBe(
            "The fit line is a whole number from 0 to 100.",
        );
        expect(act).not.toHaveBeenCalled();
    });

    it("cancels with Escape and saves with Ctrl+Enter", async () => {
        renderCard(fixture("Plan, draft"));
        fireEvent.click(screen.getByRole("button", { name: "Edit fit line" }));
        const input = screen.getByLabelText("Propose people scoring at or above");
        fireEvent.keyDown(input, { key: "Escape" });
        expect(screen.queryByLabelText("Propose people scoring at or above")).toBeNull();
        fireEvent.click(screen.getByRole("button", { name: "Edit fit line" }));
        fireEvent.change(screen.getByLabelText("Propose people scoring at or above"), {
            target: { value: "85" },
        });
        fireEvent.keyDown(screen.getByLabelText("Propose people scoring at or above"), {
            key: "Enter",
            ctrlKey: true,
        });
        await waitFor(() => {
            expect(screen.getByRole("region", { name: "Fit line" }).textContent).toContain(
                "People scoring 85 or above are proposed to you.",
            );
        });
    });

    it("edits the rubric, criteria and sequence as lists", async () => {
        const { act } = renderCard(fixture("Plan, draft"));
        fireEvent.click(screen.getByRole("button", { name: "Edit how I'll score" }));
        fireEvent.click(screen.getByRole("button", { name: "Remove line 4" }));
        fireEvent.click(screen.getByRole("button", { name: "Add line" }));
        fireEvent.change(screen.getByLabelText("Rubric line 4"), {
            target: { value: "Open source" },
        });
        fireEvent.change(screen.getByLabelText("Weight for line 4"), { target: { value: "15" } });
        expect(screen.getByText("100")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        await waitFor(() => {
            expect(act).toHaveBeenCalledTimes(1);
        });
        expect(must(act.mock.calls[0])[1]).toMatchObject({
            value: [
                { line: "Payments or ledger experience", weight: 35 },
                { line: "Go or Java in production", weight: 25 },
                { line: "Seniority and scope", weight: 25 },
                { line: "Open source", weight: 15 },
            ],
        });

        fireEvent.click(screen.getByRole("button", { name: "Edit who to look for" }));
        fireEvent.change(screen.getByLabelText("Must have"), {
            target: { value: "Payments\nGo\n\ngo" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        await waitFor(() => {
            expect(act).toHaveBeenCalledTimes(2);
        });
        expect(must(act.mock.calls[1])[1]).toMatchObject({ value: { must: ["Payments", "Go"] } });

        // The sequence is one of the search's rules, so it saves through set_rules.
        fireEvent.click(screen.getByRole("button", { name: "Edit sequence" }));
        fireEvent.click(screen.getByRole("button", { name: "Add step" }));
        fireEvent.change(screen.getByLabelText("Channel for step 4"), {
            target: { value: "linkedin" },
        });
        fireEvent.change(screen.getByLabelText("Day for step 1"), { target: { value: "2" } });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        await waitFor(() => {
            expect(act).toHaveBeenCalledTimes(3);
        });
        expect(must(act.mock.calls[2])[0]).toBe("set_rules");
        expect(must(act.mock.calls[2])[1]).toMatchObject({
            sequence: [
                { day: 2, channel: "email" },
                { day: 3, channel: "email" },
                { day: 7, channel: "linkedin" },
                { day: 10, channel: "linkedin" },
            ],
        });
    });

    it("sets this search's autonomy, then puts the default back", async () => {
        renderCard(fixture("Plan, draft"));
        fireEvent.click(screen.getByRole("button", { name: "Edit autonomy" }));
        fireEvent.click(screen.getByRole("radio", { name: /Autopilot/ }));
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        await waitFor(() => {
            expect(screen.getByRole("region", { name: "Autonomy" }).textContent).toContain(
                "This search",
            );
        });
        fireEvent.click(
            within(screen.getByRole("region", { name: "Autonomy" })).getByRole("button", {
                name: "Use my default",
            }),
        );
        await waitFor(() => {
            expect(screen.getByRole("region", { name: "Autonomy" }).textContent).toContain(
                "Your default",
            );
        });
    });

    it("shows the API's refusal when a save fails, and keeps the editor open", async () => {
        renderCard(fixture("Plan, draft"), () =>
            Promise.reject(
                new ApiError(422, { code: "bad_args", message: "role.title: Field required" }),
            ),
        );
        fireEvent.click(screen.getByRole("button", { name: "Edit role" }));
        fireEvent.change(screen.getByLabelText("Company"), { target: { value: "Acme" } });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect((await screen.findByRole("alert")).textContent).toBe("role.title: Field required.");
        expect(screen.getByLabelText("Company")).toBeTruthy();
    });

    it("starts the search, then shows it running", async () => {
        renderCard(fixture("Plan, draft"));
        fireEvent.click(screen.getByRole("button", { name: "Start search" }));
        await waitFor(() => {
            expect(screen.queryByRole("button", { name: "Start search" })).toBeNull();
        });
        expect(screen.getByText("Running")).toBeTruthy();
        expect(
            screen.getByText("Running. Change any part and Parley uses it from the next step."),
        ).toBeTruthy();
    });

    it("says why Start is off while the plan isn't ready, and shows a refused start", async () => {
        renderCard(fixture("Plan, not ready"));
        expect(
            screen.getByRole<HTMLButtonElement>("button", { name: "Start search" }).disabled,
        ).toBe(true);
        expect(
            screen.getByText("Before starting: Add the job title. Add at least one rubric line."),
        ).toBeTruthy();
        cleanup();
        renderCard(fixture("Plan, draft"), () =>
            Promise.reject(
                new ApiError(409, {
                    code: "action_refused",
                    message: "This search is already running.",
                }),
            ),
        );
        fireEvent.click(screen.getByRole("button", { name: "Start search" }));
        expect((await screen.findByRole("alert")).textContent).toBe(
            "This search is already running.",
        );
    });
});

describe("ProposalCard, FileCard and unknown cards", () => {
    it("shows what a suggestion changes, then accepts it", async () => {
        renderCard(fixture("Suggestion, rubric"));
        const card = screen.getByRole("region", { name: "Suggestion from Parley" });
        expect(card.getAttribute("data-need")).toBe("true");
        expect(card.textContent).toContain(
            "You skipped 9 of the last 12 people without payments experience.",
        );
        expect(card.textContent).toContain(
            "Rubric: Payments or ledger experience 45%, Go or Java in production 25%",
        );
        fireEvent.click(within(card).getByRole("button", { name: "Accept" }));
        await waitFor(() => {
            expect(screen.getByText("Accepted.")).toBeTruthy();
        });
        expect(
            screen
                .getByRole("region", { name: "Suggestion from Parley" })
                .getAttribute("data-need"),
        ).toBeNull();
        cleanup();
        renderCard(fixture("Suggestion, rubric"));
        fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
        expect(screen.getByText("Dismissed.")).toBeTruthy();
    });

    it("lists the people a lifted exclusion stopped, then resumes them", async () => {
        const { act } = renderCard(fixture("Resume, after a lifted exclusion"));
        const card = screen.getByRole("region", { name: "People an exclusion had stopped" });
        expect(card.textContent).toContain(
            "Maya Okafor, Lumen Pay · Senior Backend Engineer, Payments, approved, nothing sent yet",
        );
        expect(card.textContent).toContain(
            "Dan Ray, Lumen Pay · Senior Backend Engineer, Payments, contacted",
        );
        fireEvent.click(within(card).getByRole("button", { name: "Resume" }));
        await waitFor(() => {
            expect(screen.getByText("Picked up again.")).toBeTruthy();
        });
        expect(act).toHaveBeenCalledWith("resume");
        expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
        cleanup();
        renderCard(fixture("Resume, after a lifted exclusion"));
        fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
        await waitFor(() => {
            expect(screen.getByText("Left as they are.")).toBeTruthy();
        });
    });

    it("has no actions on an answered suggestion", () => {
        renderCard(fixture("Suggestion, answered"));
        expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
        expect(screen.getByText("Accepted.")).toBeTruthy();
    });

    it("opens a file to its full text and closes it again", async () => {
        renderCard(fixture("File"));
        const file = screen.getByRole("region", {
            name: "File: Senior Backend Engineer, Payments.pdf",
        });
        expect(within(file).getByText("2 pages")).toBeTruthy();
        expect(file.textContent).not.toContain("double-entry ledger");
        fireEvent.click(within(file).getByRole("button", { name: "Open" }));
        await waitFor(() => {
            expect(screen.getByRole("region", { name: /File:/ }).textContent).toContain(
                "double-entry ledger",
            );
        });
        fireEvent.click(screen.getByRole("button", { name: "Show less" }));
        expect(screen.getByRole("button", { name: "Open" }).getAttribute("aria-expanded")).toBe(
            "false",
        );
    });

    it("renders a card type it doesn't know as a link to its search", () => {
        render(<CardView card={fixture("Unknown type")} act={vi.fn()} />);
        expect(screen.getByRole("link", { name: "timeline" }).getAttribute("href")).toBe(
            "/searches/fixture-draft",
        );
        expect(screen.getByText("This card can't be shown here yet.")).toBeTruthy();
    });
});

describe("PeopleCard", () => {
    it("lists people with fit and reason, and approves the selected ones", async () => {
        renderCard(fixture("People, proposed"));
        const card = screen.getByRole("region", { name: "6 proposed people" });
        expect(card.getAttribute("data-need")).toBe("true");
        expect(within(card).getByText("top 4 shown")).toBeTruthy();
        expect(within(card).getAllByRole("listitem")).toHaveLength(4);
        expect(within(card).getByLabelText("Fit 92 of 100")).toBeTruthy();
        expect(
            within(card).getByText(
                "Led the move from nightly batch to real-time settlement on a Go ledger.",
            ),
        ).toBeTruthy();
        expect(
            within(card).getByText("Staff Engineer, Payments at Lumen Pay · 9 yrs · Toronto"),
        ).toBeTruthy();
        const approve = within(card).getByRole<HTMLButtonElement>("button", {
            name: "Approve selected",
        });
        expect(approve.disabled).toBe(true);

        fireEvent.click(within(card).getByRole("checkbox", { name: "Select Maya Okafor" }));
        fireEvent.click(within(card).getByRole("checkbox", { name: "Select Daniel Reyes" }));
        expect(within(card).getByText("+2 more · 2 selected")).toBeTruthy();
        fireEvent.click(approve);
        const after = await screen.findByRole("region", { name: "4 proposed people" });
        expect(within(after).getByRole("status").textContent).toBe("Approved 2 people.");
        expect(within(after).queryByText("Maya Okafor")).toBeNull();
        expect(within(after).getByText("+2 more · 0 selected")).toBeTruthy();
    });

    it("undoes the last decision from its status line", async () => {
        renderCard(fixture("People, proposed"));
        fireEvent.click(screen.getByRole("checkbox", { name: "Select Maya Okafor" }));
        fireEvent.click(screen.getByRole("checkbox", { name: "Select Daniel Reyes" }));
        fireEvent.click(screen.getByRole("button", { name: "Approve selected" }));
        expect(await screen.findByText("Approved 2 people.")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Undo" }));
        const after = await screen.findByRole("region", { name: "6 proposed people" });
        expect(within(after).getByRole("status").textContent).toBe(
            "Moved 2 people back to waiting.",
        );
        expect(within(after).getByText("Maya Okafor")).toBeTruthy();
        expect(within(after).queryByRole("button", { name: "Undo" })).toBeNull();
    });

    it("selects all, skips, and clears the selection", async () => {
        renderCard(fixture("People, proposed"));
        fireEvent.click(screen.getByRole("button", { name: "Select all" }));
        expect(screen.getByText("+2 more · 4 selected")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
        expect(screen.getByText("+2 more · 0 selected")).toBeTruthy();
        fireEvent.click(screen.getByRole("checkbox", { name: "Select Kwame Mensah" }));
        fireEvent.click(screen.getByRole("button", { name: "Skip selected" }));
        expect(await screen.findByText("Skipped 1 person.")).toBeTruthy();
    });

    it("moves, selects and opens with the keyboard", () => {
        const opened: string[] = [];
        render(
            <CardEventsContext.Provider value={{ onOpenCandidate: (id) => opened.push(id) }}>
                <CardView card={fixture("People, proposed")} act={vi.fn()} />
            </CardEventsContext.Provider>,
        );
        const rows = screen.getAllByRole("listitem");
        must(rows[0]).focus();
        fireEvent.keyDown(must(rows[0]), { key: "j" });
        expect(document.activeElement).toBe(rows[1]);
        fireEvent.keyDown(must(rows[1]), { key: "ArrowDown" });
        expect(document.activeElement).toBe(rows[2]);
        fireEvent.keyDown(must(rows[2]), { key: "k" });
        expect(document.activeElement).toBe(rows[1]);
        fireEvent.keyDown(must(rows[1]), { key: "x" });
        expect(
            screen
                .getByRole("checkbox", { name: "Select Daniel Reyes" })
                .getAttribute("aria-checked"),
        ).toBe("true");
        fireEvent.keyDown(must(rows[1]), { key: " " });
        expect(
            screen
                .getByRole("checkbox", { name: "Select Daniel Reyes" })
                .getAttribute("aria-checked"),
        ).toBe("false");
        fireEvent.keyDown(must(rows[1]), { key: "Enter" });
        fireEvent.click(screen.getByRole("button", { name: "Maya Okafor" }));
        expect(opened).toEqual(["fixture-daniel", "fixture-maya"]);
    });

    it("says when no one is waiting, and shows a refused action", async () => {
        renderCard(fixture("People, none waiting"));
        expect(screen.getByText(/No one is waiting for your approval/)).toBeTruthy();
        expect(
            screen.getByRole("region", { name: "0 proposed people" }).getAttribute("data-need"),
        ).toBeNull();
        expect(screen.queryByRole("button", { name: "Approve selected" })).toBeNull();
        cleanup();

        renderCard(fixture("People, proposed"), () =>
            Promise.reject(
                new ApiError(409, {
                    code: "action_refused",
                    message: "Maya Okafor was already contacted from another search.",
                }),
            ),
        );
        fireEvent.click(screen.getByRole("checkbox", { name: "Select Maya Okafor" }));
        fireEvent.click(screen.getByRole("button", { name: "Approve selected" }));
        expect((await screen.findByRole("alert")).textContent).toBe(
            "Maya Okafor was already contacted from another search.",
        );
    });
});

describe("PersonCard", () => {
    it("shows the evidence and reach, and approves", async () => {
        renderCard(fixture("Person, proposed"));
        const card = screen.getByRole("region", { name: "Candidate: Maya Okafor" });
        expect(card.getAttribute("data-need")).toBe("true");
        expect(within(card).getByText("Waiting for your approval")).toBeTruthy();
        const evidence = within(card).getByRole("region", { name: "Evidence by rubric line" });
        expect(
            within(evidence)
                .getAllByRole("listitem")
                .map((li) => li.textContent),
        ).toEqual([
            "Payments or ledger experiencemet35%",
            "Go or Java in productionmet25%",
            "Seniority and scopemet25%",
            "Location fitpartial15%",
        ]);
        expect(
            within(card).getByRole("region", { name: "How to reach them" }).textContent,
        ).toContain("Not found yet.");
        fireEvent.click(within(card).getByRole("button", { name: "Approve" }));
        expect(await screen.findByText("Approved Maya Okafor.")).toBeTruthy();
        expect(
            screen
                .getByRole("region", { name: "Candidate: Maya Okafor" })
                .getAttribute("data-need"),
        ).toBeNull();
        // Approved people can still be skipped, but not approved again.
        expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
        expect(screen.getByRole("button", { name: "Skip" })).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Move back to waiting" }));
        expect(await screen.findByText("Moved Maya Okafor back to waiting.")).toBeTruthy();
        expect(screen.getByText("Waiting for your approval")).toBeTruthy();
    });

    it("offers no stage change once someone has been contacted", () => {
        renderCard(fixture("Person, contacted"));
        expect(screen.getByText("Contacted")).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
        expect(screen.queryByRole("button", { name: "Skip" })).toBeNull();
        expect(screen.getByText("tomas.alvarez@gmail.com")).toBeTruthy();
        expect(screen.getByText("Verified address")).toBeTruthy();
        expect(screen.getByText("Personal, used first")).toBeTruthy();
        expect(screen.getByText("tomas.alvarez@example.com")).toBeTruthy();
        expect(screen.getByText("Found, not verified yet")).toBeTruthy();
        expect(screen.getByText("Work")).toBeTruthy();
    });

    it("fills the sheet, with A to approve, S to skip and a close button", async () => {
        const onClose = vi.fn();
        let card = fixture("Person, proposed");
        const act = vi.fn((verb: string, args: Record<string, unknown> = {}) => {
            card = fakeAct(card, verb, args);
            view.rerender(tree());
            return Promise.resolve(card);
        });
        const tree = () => (
            <CardPlacementContext.Provider value={{ place: "sheet", onClose }}>
                <CardView card={card} act={act} />
            </CardPlacementContext.Provider>
        );
        const view = render(tree());
        expect(screen.getByRole("heading", { name: "Maya Okafor", level: 2 })).toBeTruthy();
        expect(screen.getByRole("img", { name: "Fit 92 of 100" })).toBeTruthy();
        expect(screen.getByRole("region", { name: "Career" }).textContent).toContain("2021 to now");
        expect(
            screen.getByRole("region", { name: "Why Parley scored them this way" }),
        ).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Close the sheet" }));
        expect(onClose).toHaveBeenCalled();

        fireEvent.keyDown(window, { key: "a" });
        await screen.findByText("Approved Maya Okafor.");
        fireEvent.keyDown(window, { key: "s" });
        expect(await screen.findByText("Skipped Maya Okafor.")).toBeTruthy();
    });

    it("leaves A to a reply card shown in the sheet instead of approving the person", () => {
        const act = vi.fn((verb: string, args: Record<string, unknown> = {}) =>
            Promise.resolve(fakeAct(fixture("Person, proposed"), verb, args)),
        );
        render(
            <CardPlacementContext.Provider value={{ place: "sheet", onClose: () => undefined }}>
                <CardView card={fixture("Person, proposed")} act={act} />
                <CardView
                    card={fixture("Reply, with an answer drafted")}
                    act={vi.fn(() => Promise.resolve(fixture("Reply, with an answer drafted")))}
                />
            </CardPlacementContext.Provider>,
        );
        const reply = screen.getByRole("region", { name: /Fatima Haddad/ });
        fireEvent.keyDown(reply, { key: "a" });
        expect(act).not.toHaveBeenCalled();
    });
});

describe("the next step on a person", () => {
    it("shows what happens next, with Pause, Send now and Take over", async () => {
        const card: CardOut = {
            ...fixtureOf("Person, proposed", "person"),
            stage: "contacted",
            can_approve: false,
            can_skip: false,
            can_pause: true,
            can_send_now: true,
            can_take_over: true,
            next_step: {
                kind: "send",
                label: "Follow-up",
                at: "2026-12-03T14:00:00Z",
                message_id: "m2",
                decision_id: null,
                until_reply: true,
            },
            next_step_line: "Follow-up to Maya sends Thu 9:00 AM unless Maya replies",
        };
        renderCard(card, (verb) =>
            Promise.resolve({
                ...card,
                paused: verb === "pause",
                can_pause: verb !== "pause",
                can_resume: verb === "pause",
            }),
        );
        const next = screen.getByTestId("next-step");
        expect(next.textContent).toContain(
            "Follow-up to Maya sends Thu 9:00 AM unless Maya replies",
        );
        expect(within(next).getByRole("button", { name: "Send now" })).toBeTruthy();
        expect(within(next).getByRole("button", { name: "Take over" })).toBeTruthy();
        fireEvent.click(within(next).getByRole("button", { name: "Pause" }));
        await waitFor(() => {
            expect(screen.getByTestId("next-step").textContent).toContain("Paused.");
        });
        expect(
            within(screen.getByTestId("next-step")).getByRole("button", { name: "Resume" }),
        ).toBeTruthy();
    });

    it("says when Parley won't contact someone", () => {
        render(
            <CardView
                card={{ ...fixtureOf("Person, proposed", "person"), do_not_contact: "opted_out" }}
                act={vi.fn()}
            />,
        );
        expect(screen.getByTestId("next-step").textContent).toContain(
            "Unsubscribed. Parley won't contact them again.",
        );
    });
});

describe("editor focus", () => {
    const nextFrame = () =>
        new Promise<void>((resolve) =>
            requestAnimationFrame(() => {
                resolve();
            }),
        );

    for (const [title, region, editor] of [
        ["Draft, intro email", /^Intro email to /, "Edit draft"],
        ["Reply, with an answer drafted", / replied$/, "Edit answer"],
    ] as const) {
        it(`${title}: Edit focuses the message, and a click into the subject keeps focus there`, async () => {
            renderCard(fixture(title));
            const card = must(screen.getAllByRole("region", { name: region })[0]);
            fireEvent.click(within(card).getByRole("button", { name: "Edit" }));
            const form = within(card).getByRole("form", { name: editor });
            // Focus moves into the editor as it opens, not a frame later.
            expect(form.contains(document.activeElement)).toBe(true);
            expect(document.activeElement?.tagName).toBe("TEXTAREA");
            const subject = within(form).queryByLabelText("Subject");
            if (!subject) return;
            subject.focus();
            await nextFrame();
            await nextFrame();
            expect(document.activeElement).toBe(subject);
        });
    }
});
