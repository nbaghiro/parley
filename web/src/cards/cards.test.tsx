import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/http";
import type { CardOut } from "@/lib/api/conversation";

import { FIXTURES, fakeAct } from "./fixtures";
import { CardView } from "./registry";

afterEach(cleanup);

function fixture(title: string): CardOut {
  const found = FIXTURES.find((f) => f.title === title);
  if (!found) throw new Error(title);
  return found.card;
}

/** Renders a card whose actions go through `fakeAct` (or a given actor) and re-render it. */
function renderCard(initial: CardOut, actor?: (verb: string, args: Record<string, unknown>) => Promise<CardOut>) {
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
    const plan = screen.getByRole("region", { name: "Plan: Senior Backend Engineer, Payments" });
    expect(within(plan).getByText("Northwind · Toronto or remote in Canada · Draft")).toBeTruthy();
    for (const name of ["Role", "Objective", "Who to look for", "How I'll score", "Fit line", "Sequence", "Hand off when"]) {
      expect(within(plan).getByRole("region", { name })).toBeTruthy();
    }
    const line = within(plan).getByRole("region", { name: "Fit line" });
    expect(line.textContent).toContain("People scoring 80 or above are proposed to you.");
    expect(line.textContent).toContain("You, Nov 27");
    expect(within(plan).getByText("3 touches over 7 days")).toBeTruthy();
    expect(within(plan).getByText("Nothing runs until you start it.")).toBeTruthy();
  });

  it("edits a section and sends edit_section with the cleaned value", async () => {
    const { act } = renderCard(fixture("Plan, draft"));
    fireEvent.click(screen.getByRole("button", { name: "Edit objective" }));
    const box = screen.getByLabelText("What this search should achieve");
    fireEvent.change(box, { target: { value: "  Hire two engineers for payouts.  " } });
    // Other sections can't be opened while one is being edited, and Start waits.
    expect(screen.queryByRole("button", { name: "Edit role" })).toBeNull();
    expect((screen.getByRole("button", { name: "Start search" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit objective" })).toBeNull());
    expect(act).toHaveBeenCalledWith("edit_section", { section: "objective", value: "Hire two engineers for payouts." });
    expect(screen.getByText("Hire two engineers for payouts.")).toBeTruthy();
  });

  it("checks a section before saving and says what to fix", () => {
    const { act } = renderCard(fixture("Plan, draft"));
    fireEvent.click(screen.getByRole("button", { name: "Edit fit line" }));
    fireEvent.change(screen.getByLabelText("Propose people scoring at or above"), { target: { value: "120" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert").textContent).toBe("The fit line is a whole number from 0 to 100.");
    expect(act).not.toHaveBeenCalled();
  });

  it("cancels with Escape and saves with Ctrl+Enter", async () => {
    const { act } = renderCard(fixture("Plan, draft"));
    fireEvent.click(screen.getByRole("button", { name: "Edit fit line" }));
    const input = screen.getByLabelText("Propose people scoring at or above");
    fireEvent.keyDown(input, { key: "Escape" });
    expect(screen.queryByLabelText("Propose people scoring at or above")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Edit fit line" }));
    fireEvent.change(screen.getByLabelText("Propose people scoring at or above"), { target: { value: "85" } });
    fireEvent.keyDown(screen.getByLabelText("Propose people scoring at or above"), { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(act).toHaveBeenCalledWith("edit_section", { section: "line", value: 85 }));
  });

  it("edits the rubric, criteria and sequence as lists", async () => {
    const { act } = renderCard(fixture("Plan, draft"));
    fireEvent.click(screen.getByRole("button", { name: "Edit how i'll score" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove line 4" }));
    fireEvent.click(screen.getByRole("button", { name: "Add line" }));
    fireEvent.change(screen.getByLabelText("Rubric line 4"), { target: { value: "Open source" } });
    fireEvent.change(screen.getByLabelText("Weight for line 4"), { target: { value: "15" } });
    expect(screen.getByText("100")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(act).toHaveBeenCalledTimes(1));
    const rubric = act.mock.calls[0]![1] as { value: { line: string; weight: number }[] };
    expect(rubric.value.map((l) => [l.line, l.weight])).toEqual([
      ["Payments or ledger experience", 35],
      ["Go or Java in production", 25],
      ["Seniority and scope", 25],
      ["Open source", 15],
    ]);

    fireEvent.click(screen.getByRole("button", { name: "Edit who to look for" }));
    fireEvent.change(screen.getByLabelText("Must have"), { target: { value: "Payments\nGo\n\ngo" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(act).toHaveBeenCalledTimes(2));
    expect((act.mock.calls[1]![1] as { value: { must: string[] } }).value.must).toEqual(["Payments", "Go"]);

    fireEvent.click(screen.getByRole("button", { name: "Edit sequence" }));
    fireEvent.click(screen.getByRole("button", { name: "Add step" }));
    fireEvent.change(screen.getByLabelText("Channel for step 4"), { target: { value: "linkedin" } });
    fireEvent.change(screen.getByLabelText("Day for step 1"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(act).toHaveBeenCalledTimes(3));
    const steps = (act.mock.calls[2]![1] as { value: { day: number; channel: string }[] }).value;
    expect(steps.map((s) => [s.day, s.channel])).toEqual([
      [2, "email"],
      [4, "email"],
      [7, "linkedin"],
      [10, "linkedin"],
    ]);
  });

  it("shows the API's refusal when a save fails, and keeps the editor open", async () => {
    renderCard(fixture("Plan, draft"), () => Promise.reject(new ApiError(422, { code: "bad_args", message: "role.title: Field required" })));
    fireEvent.click(screen.getByRole("button", { name: "Edit role" }));
    fireEvent.change(screen.getByLabelText("Company"), { target: { value: "Acme" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("alert")).textContent).toBe("role.title: Field required.");
    expect(screen.getByLabelText("Company")).toBeTruthy();
  });

  it("starts the search, then shows it as live", async () => {
    const { act } = renderCard(fixture("Plan, draft"));
    fireEvent.click(screen.getByRole("button", { name: "Start search" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Start search" })).toBeNull());
    expect(act).toHaveBeenCalledWith("start");
    expect(screen.getByText("Live")).toBeTruthy();
    expect(screen.getByText("Started. Change any section and Parley uses it from the next run.")).toBeTruthy();
  });

  it("says why Start is off while the plan isn't ready, and shows a refused start", async () => {
    renderCard(fixture("Plan, not ready"));
    expect((screen.getByRole("button", { name: "Start search" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Before starting: Add the job title. Add at least one rubric line.")).toBeTruthy();
    cleanup();
    renderCard(fixture("Plan, draft"), () => Promise.reject(new ApiError(409, { code: "action_refused", message: "This search is already running." })));
    fireEvent.click(screen.getByRole("button", { name: "Start search" }));
    expect((await screen.findByRole("alert")).textContent).toBe("This search is already running.");
  });
});

describe("NoticeCard, FileCard and unknown cards", () => {
  it("runs a notice's fix and dismiss, and shows it resolved", async () => {
    const { act } = renderCard(fixture("Notice, needs you"));
    const notice = screen.getByRole("region", { name: "Notice" });
    expect(notice.getAttribute("data-need")).toBe("true");
    fireEvent.click(within(notice).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByText("Resolved")).toBeTruthy());
    expect(act).toHaveBeenCalledWith("retry");
    expect(screen.getByRole("region", { name: "Notice" }).getAttribute("data-need")).toBeNull();
    cleanup();
    const second = renderCard(fixture("Notice, error"));
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(second.act).toHaveBeenCalledWith("dismiss"));
  });

  it("opens a file to its full text and closes it again", async () => {
    const { act } = renderCard(fixture("File"));
    const file = screen.getByRole("region", { name: "File: Senior Backend Engineer, Payments.pdf" });
    expect(within(file).getByText("2 pages")).toBeTruthy();
    expect(file.textContent).not.toContain("double-entry ledger");
    fireEvent.click(within(file).getByRole("button", { name: "Open" }));
    await waitFor(() => expect(screen.getByRole("region", { name: /File:/ }).textContent).toContain("double-entry ledger"));
    expect(act).toHaveBeenCalledWith("open");
    fireEvent.click(screen.getByRole("button", { name: "Show less" }));
    expect(screen.getByRole("button", { name: "Open" }).getAttribute("aria-expanded")).toBe("false");
  });

  it("renders a card type it doesn't know as a link to its search", () => {
    render(<CardView card={fixture("Unknown type")} act={vi.fn()} />);
    expect(screen.getByRole("link", { name: "People" }).getAttribute("href")).toBe("/searches/fixture-draft");
    expect(screen.getByText("This card can't be shown here yet.")).toBeTruthy();
  });
});
