import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
  resetUrl = true,
) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [] },
    "GET /api/settings": { body: settings },
    "PUT /api/settings": (body) => ({ status: put.status ?? 200, body: put.body ?? body }),
    "GET /api/connections": { body: [] },
    "GET /api/never-contact": { body: [] },
    ...extra,
  });
  restore = api.restore;
  undo = fakeDevAuth({ signedIn: true }).restore;
  calls = api.calls;
  if (resetUrl) window.history.replaceState(null, "", "/settings");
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
  it("saves the footer and the summary time, and points to Ground rules for the rest", async () => {
    start();
    await screen.findByRole("heading", { name: "Settings" });
    expect(screen.queryByRole("radio", { name: /Intros only/ })).toBeNull();
    expect(screen.queryByLabelText("Send at most")).toBeNull();
    expect(screen.getByRole("main").querySelector('p a[href="/rules"]')?.textContent).toBe("Ground rules");
    expect(saveButtons()[0]!.hasAttribute("disabled")).toBe(true);

    fireEvent.change(screen.getByLabelText("Postal address"), { target: { value: "100 King St W, Toronto ON" } });
    fireEvent.change(screen.getByLabelText("Write my summary of the day at"), { target: { value: "06:30" } });
    fireEvent.click(saveButtons()[0]!);
    expect(await screen.findByText("Your rules are saved. They apply from the next action.")).toBeTruthy();
    expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({
      brief_at: "06:30",
      footer: { name: "Avery Chen", address: "100 King St W, Toronto ON" },
      daily_limit: AVERY.rules.daily_limit,
      handoff: AVERY.rules.handoff,
    });
  });

  it("blocks a summary time that isn't a time, and an empty footer name", async () => {
    start();
    await screen.findByRole("heading", { name: "Settings" });
    fireEvent.change(screen.getByLabelText("Write my summary of the day at"), { target: { value: "7am" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: " " } });
    fireEvent.click(saveButtons()[0]!);
    expect(await screen.findByText("Use a time like 07:00.")).toBeTruthy();
    expect(screen.getByText("Add the name your emails are signed with.")).toBeTruthy();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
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
    // The provider keys and the Gmail card each offer Try again.
    expect((await screen.findAllByText(/Try again/)).length).toBe(2);
  });

  it("connects Gmail through Google and says how it went when the page comes back", async () => {
    start(AVERY.rules, {}, {
      "GET /api/connections/gmail/start": (_body, url) => ({ body: { url: `https://accounts.google.com/auth?return=${url.searchParams.get("return_to")}` } }),
    });
    const gmail = await screen.findByRole("region", { name: "Gmail" });
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    expect(within(gmail).getByTestId("gmail-status").textContent).toBe("Not connected");
    fireEvent.click(within(gmail).getByRole("button", { name: "Connect Gmail" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://accounts.google.com/auth?return=/settings"));
  });

  it("reads ?gmail= once, shows the connected address, and disconnects after asking", async () => {
    let connected = true;
    window.history.replaceState(null, "", "/settings?gmail=connected");
    start(AVERY.rules, {}, {
      "GET /api/connections": () => ({ body: connected ? [{ provider: "gmail", status: "ok", handle: "avery@northwind.example" }] : [] }),
      "DELETE /api/connections/gmail": () => {
        connected = false;
        return { status: 204 };
      },
    }, false);
    const gmail = await screen.findByRole("region", { name: "Gmail" });
    expect(within(gmail).getByRole("status").textContent).toMatch(/^Gmail is connected\./);
    await waitFor(() => expect(within(gmail).getByTestId("gmail-status").textContent).toBe("Connected as avery@northwind.example"));
    await waitFor(() => expect(window.location.search).toBe(""));

    fireEvent.click(within(gmail).getByRole("button", { name: "Disconnect" }));
    fireEvent.click(within(gmail).getByRole("button", { name: "Keep it" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(within(gmail).getByRole("button", { name: "Disconnect" }));
    fireEvent.click(within(gmail).getByRole("button", { name: "Disconnect" }));
    await within(gmail).findByText("Gmail is disconnected. Approved emails wait until you connect it again.");
    expect(within(gmail).getByTestId("gmail-status").textContent).toBe("Not connected");
  });

  it("a status read that was already on its way doesn't bring Gmail back after a disconnect", async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    start(AVERY.rules, {}, {
      // The read is still on its way when the recruiter disconnects (the card shows what the
      // session said meanwhile), and answers with the old connection after the disconnect.
      "GET /api/connections": async () => {
        await held;
        return { body: [{ provider: "gmail", status: "ok", handle: "avery@northwind.example" }] };
      },
      "DELETE /api/connections/gmail": () => ({ status: 204 }),
      "GET /api/me": { body: { ...AVERY, connections: [{ provider: "gmail", status: "ok" }] } },
    });
    const gmail = await screen.findByRole("region", { name: "Gmail" });
    expect(within(gmail).getByTestId("gmail-status").textContent).toBe("Connected");
    fireEvent.click(within(gmail).getByRole("button", { name: "Disconnect" }));
    fireEvent.click(within(gmail).getByRole("button", { name: "Disconnect" }));
    await within(gmail).findByText("Gmail is disconnected. Approved emails wait until you connect it again.");
    release();
    await waitFor(() => expect(gmail.getAttribute("aria-busy")).toBeNull());
    expect(within(gmail).getByTestId("gmail-status").textContent).toBe("Not connected");
  });

  it("says when Gmail's status couldn't be loaded, and Try again loads it", async () => {
    let fail = true;
    start(AVERY.rules, {}, {
      "GET /api/connections": () => (fail ? { status: 500, body: {} } : { body: [{ provider: "gmail", status: "ok", handle: "avery@northwind.example" }] }),
    });
    const gmail = await screen.findByRole("region", { name: "Gmail" });
    await waitFor(() => expect(within(gmail).getByRole("alert").textContent).toBe("Gmail's status couldn't be loaded."));
    fail = false;
    fireEvent.click(within(gmail).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(within(gmail).getByTestId("gmail-status").textContent).toBe("Connected as avery@northwind.example"));
    expect(within(gmail).queryByRole("alert")).toBeNull();
  });

  it("asks to reconnect a Gmail that stopped working, and says when access was refused", async () => {
    window.history.replaceState(null, "", "/settings?gmail=denied");
    start(AVERY.rules, {}, { "GET /api/connections": { body: [{ provider: "gmail", status: "failed", handle: "avery@northwind.example" }] } }, false);
    const gmail = await screen.findByRole("region", { name: "Gmail" });
    expect(within(gmail).getByRole("alert").textContent).toMatch(/access wasn't granted/);
    await waitFor(() => expect(within(gmail).getByRole("button", { name: "Reconnect Gmail" })).toBeTruthy());
    expect(gmail.getAttribute("data-need")).toBe("true");
  });

});
