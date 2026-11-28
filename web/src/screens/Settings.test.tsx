import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import { resetSearches } from "@/lib/searches";
import { resetThemeStore } from "@/ui/theme";
import { AVERY, fakeApi, type FakeCall, type FakeHandler, type FakeReply } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;
let calls: FakeCall[] = [];

function start(
  settings: unknown = AVERY.rules,
  put: { status?: number; body?: unknown } = {},
  extra: Record<string, FakeHandler | FakeReply> = {},
) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [] },
    "GET /api/settings": { body: settings },
    "PUT /api/settings": (body) => ({ status: put.status ?? 200, body: put.body ?? body }),
    "GET /api/connections": { body: [] },
    ...extra,
  });
  restore = api.restore;
  undo = fakeDevAuth({ signedIn: true }).restore;
  calls = api.calls;
  window.history.replaceState(null, "", "/settings");
  render(<App />);
}

beforeEach(() => {
  resetSearches();
  resetThemeStore();
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  restore?.();
  undo?.();
  window.history.replaceState(null, "", "/");
});

function saveButtons() {
  return screen.getAllByRole("button", { name: "Save changes" });
}

describe("Settings", () => {
  it("starts clean, saves a changed rule and confirms it", async () => {
    start({ ...AVERY.rules, daily_limit: 40 });
    await screen.findByRole("heading", { name: "Settings" });
    expect(saveButtons()[0]!.hasAttribute("disabled")).toBe(true);

    fireEvent.click(screen.getByRole("radio", { name: /Intros only/ }));
    fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "25" } });
    fireEvent.change(screen.getByLabelText("Postal address"), { target: { value: "100 King St W, Toronto ON" } });
    expect(screen.getByText("You have unsaved changes.")).toBeTruthy();
    fireEvent.click(saveButtons()[0]!);

    expect(await screen.findByText("Your rules are saved. They apply from the next action.")).toBeTruthy();
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.body).toMatchObject({
      approval: "intro_only",
      daily_limit: 25,
      footer: { name: "Avery Chen", address: "100 King St W, Toronto ON" },
    });
  });

  it("blocks saving a broken rule and says why", async () => {
    start();
    await screen.findByRole("heading", { name: "Settings" });
    fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "0" } });
    fireEvent.click(saveButtons()[0]!);
    expect(await screen.findByText("Use a whole number from 1 to 200.")).toBeTruthy();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("adds and removes hand-off rules", async () => {
    start();
    await screen.findByRole("heading", { name: "Settings" });
    fireEvent.change(screen.getByLabelText("New hand-off rule"), { target: { value: "asks about visas" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect((screen.getByLabelText("Hand-off rule 4") as HTMLInputElement).value).toBe("asks about visas");
    fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[0]!);
    fireEvent.click(saveButtons()[0]!);
    await screen.findByText(/Your rules are saved/);
    expect((calls.find((c) => c.method === "PUT")?.body as { handoff: string[] }).handoff).toEqual([
      "asks to speak to a person",
      "wants to reschedule",
      "asks about visas",
    ]);
  });

  it("keeps an edit made before the settings refresh arrives, even one that cleans to the same rules", async () => {
    let answer: (reply: { body: unknown }) => void = () => {};
    const api = fakeApi({
      "GET /api/me": { body: AVERY },
      "GET /api/searches": { body: [] },
      "GET /api/settings": () => new Promise((resolve) => (answer = resolve)),
    });
    restore = api.restore;
    undo = fakeDevAuth({ signedIn: true }).restore;
    window.history.replaceState(null, "", "/settings");
    render(<App />);
    await screen.findByRole("heading", { name: "Settings" });
    const first = AVERY.rules.handoff[0]!;
    fireEvent.change(screen.getByLabelText("New hand-off rule"), { target: { value: ` ${first.toUpperCase()} ` } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    const added = `Hand-off rule ${AVERY.rules.handoff.length + 1}`;
    expect(screen.getByLabelText(added)).toBeTruthy();
    answer({ body: AVERY.rules });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect((screen.getByLabelText(added) as HTMLInputElement).value).toBe(first.toUpperCase());
  });

  it("shows the API's error when saving fails", async () => {
    start(AVERY.rules, { status: 500, body: { detail: "boom" } });
    await screen.findByRole("heading", { name: "Settings" });
    fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "30" } });
    fireEvent.click(saveButtons()[0]!);
    expect(await screen.findByText("Your rules couldn't be saved. Try again.")).toBeTruthy();
  });

  it("switches the theme", async () => {
    start();
    await screen.findByRole("heading", { name: "Settings" });
    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("shows the address from sign-in, with no password to change", async () => {
    start();
    await screen.findByRole("heading", { name: "Settings" });
    expect(screen.getByTestId("account-email").textContent).toBe(AVERY.user.email);
    expect(screen.getByText(/there's no password to change here/)).toBeTruthy();
    expect(screen.queryByLabelText(/password/i)).toBeNull();
  });

  it("connects a People Data Labs key, shows it connected and removes it", async () => {
    start(AVERY.rules, {}, {
      "PUT /api/connections/pdl": (body) =>
        (body as { key: string }).key === "pdl_live_0123456789abcdef"
          ? { body: { provider: "pdl", status: "ok", handle: "key ending cdef" } }
          : { status: 422, body: { detail: { code: "bad_key", message: "People Data Labs didn't accept that key." } } },
      "DELETE /api/connections/pdl": { status: 204 },
    });
    const pdl = await screen.findByRole("region", { name: "People Data Labs" });
    expect(within(pdl).getByTestId("pdl-status").textContent).toBe("Not connected");
    const box = within(pdl).getByLabelText("People Data Labs API key");
    expect((within(pdl).getByRole("button", { name: "Save key" }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(box, { target: { value: "short" } });
    fireEvent.click(within(pdl).getByRole("button", { name: "Save key" }));
    expect(within(pdl).getByRole("alert").textContent).toBe("That looks too short for an API key. Check that the whole key was copied.");
    expect(calls.some((c) => c.path === "/api/connections/pdl")).toBe(false);

    fireEvent.change(box, { target: { value: "pdl_live_0123456789abcdee" } });
    fireEvent.click(within(pdl).getByRole("button", { name: "Save key" }));
    expect((await within(pdl).findByRole("alert")).textContent).toBe("People Data Labs didn't accept that key.");

    fireEvent.change(box, { target: { value: "  pdl_live_0123456789abcdef " } });
    fireEvent.click(within(pdl).getByRole("button", { name: "Save key" }));
    await within(pdl).findByText("People Data Labs is connected.");
    expect(within(pdl).getByTestId("pdl-status").textContent).toBe("Connected, key ending cdef");
    expect(calls.filter((c) => c.method === "PUT" && c.path === "/api/connections/pdl").at(-1)?.body).toEqual({ key: "pdl_live_0123456789abcdef" });
    expect(within(pdl).queryByLabelText("People Data Labs API key")).toBeNull();

    fireEvent.click(within(pdl).getByRole("button", { name: "Remove" }));
    await within(pdl).findByText("People Data Labs is disconnected. Searches no longer use it.");
    expect(within(pdl).getByTestId("pdl-status").textContent).toBe("Not connected");
  });

  it("shows a key that stopped working and says when connections can't be loaded", async () => {
    start(AVERY.rules, {}, { "GET /api/connections": { body: [{ provider: "apollo", status: "failed", handle: "key ending 9a1b" }] } });
    const apollo = await screen.findByRole("region", { name: "Apollo" });
    await waitFor(() => expect(within(apollo).getByTestId("apollo-status").textContent).toBe("The key stopped working. Paste a new one."));
    expect(within(apollo).getByLabelText("Apollo API key")).toBeTruthy();
    cleanup();
    restore?.();
    undo?.();

    start(AVERY.rules, {}, { "GET /api/connections": { status: 500, body: { detail: "boom" } } });
    expect(await screen.findByText(/Try again/)).toBeTruthy();
  });
});
