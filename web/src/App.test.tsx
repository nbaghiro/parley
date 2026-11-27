import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { resetSearches } from "@/lib/searches";
import { AVERY, fakeApi } from "@/test/fakeApi";

import { App } from "./App";

let restore: (() => void) | undefined;

const problem = (status: number, code: string, message = "From the API.") => ({
  status,
  body: { detail: { code, message } },
});
const SIGNED_OUT = problem(401, "unauthenticated", "Please sign in to continue.");

async function confirmWith(password: string) {
  fireEvent.change(await screen.findByLabelText("Password"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm email" }));
}

function at(path: string) {
  window.history.replaceState(null, "", path);
}

beforeEach(() => {
  resetSearches();
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  restore?.();
  at("/");
});

describe("the session gate", () => {
  it("sends a signed-out visitor to sign in and remembers the page", async () => {
    restore = fakeApi({ "GET /api/me": SIGNED_OUT }).restore;
    at("/settings");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(window.location.pathname + window.location.search).toBe("/signin?next=%2Fsettings");
  });

  it("signs in and lands on the page that was asked for", async () => {
    let signedIn = false;
    const api = fakeApi({
      "GET /api/me": () => (signedIn ? { body: AVERY } : SIGNED_OUT),
      "POST /api/login": () => {
        signedIn = true;
        return { body: AVERY };
      },
      "GET /api/searches": { body: [] },
      "GET /api/settings": { body: AVERY.rules },
    });
    restore = api.restore;
    at("/signin?next=%2Fsettings");
    render(<App />);

    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "avery@northwind.example" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("heading", { name: "Settings" })).toBeTruthy();
    expect(window.location.pathname).toBe("/settings");
    expect(api.calls.find((c) => c.path === "/api/login")?.body).toEqual({
      email: "avery@northwind.example",
      password: "correct horse",
    });
  });

  it("shows the API's reason when sign-in fails", async () => {
    restore = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/login": problem(401, "invalid_credentials"),
    }).restore;
    at("/signin");
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "avery@northwind.example" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "whatever1" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toBe("That email and password don't match an account.");
    expect(screen.queryByRole("button", { name: "Send the link again" })).toBeNull();
  });

  it("offers a new link when the email isn't confirmed yet", async () => {
    const api = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/login": problem(403, "email_not_verified"),
      "POST /api/verify": { status: 202, body: { status: "sent" } },
    });
    restore = api.restore;
    at("/signin");
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "avery@northwind.example" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "whatever1" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/^Confirm your email/);
    fireEvent.click(screen.getByRole("button", { name: "Send the link again" }));
    expect(await screen.findByText(/we sent it a new link/)).toBeTruthy();
    expect(api.calls.find((c) => c.path === "/api/verify")?.body).toEqual({ email: "avery@northwind.example" });
  });

  it("checks the form before posting", async () => {
    const api = fakeApi({ "GET /api/me": SIGNED_OUT });
    restore = api.restore;
    at("/signin");
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter your email address.")).toBeTruthy();
    expect(api.calls.some((c) => c.path === "/api/login")).toBe(false);
  });

  it("says when the API can't be reached", async () => {
    restore = fakeApi({
      "GET /api/me": { status: 502 },
      "GET /api/health": { status: 502 },
    }).restore;
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Parley can't reach its server" })).toBeTruthy();
  });
});

describe("the shell", () => {
  it("opens Today with the question, the sidebar and what needs you", async () => {
    restore = fakeApi({
      "GET /api/me": { body: AVERY },
      "GET /api/searches": {
        body: [
          { id: "s1", title: "Senior Backend Engineer", status: "live", needs: 3 },
          { id: "s2", title: "Data Engineer", status: "paused", needs: 0 },
        ],
      },
    }).restore;
    render(<App />);
    expect(await screen.findByRole("heading", { name: "What should we work on, Avery?" })).toBeTruthy();
    const sidebar = screen.getByRole("complementary", { name: "Sidebar" });
    expect(sidebar.textContent).toContain("Senior Backend Engineer");
    expect(sidebar.textContent).toContain("Data Engineer");
    expect(await screen.findByText("3 need you")).toBeTruthy();
    expect(screen.getByText("3 items waiting for you")).toBeTruthy();
    expect(screen.getByText("You approve every message before it sends")).toBeTruthy();
  });

  it("explains that Parley can't answer yet when a message is sent", async () => {
    restore = fakeApi({ "GET /api/me": { body: AVERY }, "GET /api/searches": { body: [] } }).restore;
    render(<App />);
    const box = await screen.findByLabelText("Message Parley");
    expect(screen.getByText("Nothing needs you right now")).toBeTruthy();
    fireEvent.change(box, { target: { value: "Find me a payments engineer" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect((await screen.findByRole("status")).textContent).toMatch(/can't answer messages yet/);
  });

  it("goes to New search on N, but not while typing", async () => {
    restore = fakeApi({ "GET /api/me": { body: AVERY }, "GET /api/searches": { body: [] } }).restore;
    render(<App />);
    const box = await screen.findByLabelText("Message Parley");
    fireEvent.keyDown(box, { key: "n" });
    expect(window.location.pathname).toBe("/");
    fireEvent.keyDown(window, { key: "n" });
    expect(await screen.findByRole("heading", { name: "New search" })).toBeTruthy();
  });

  it("collapses the sidebar and remembers it", async () => {
    restore = fakeApi({ "GET /api/me": { body: AVERY }, "GET /api/searches": { body: [] } }).restore;
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Collapse sidebar" }));
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeTruthy();
    expect(localStorage.getItem("parley.sidebar.collapsed")).toBe("1");
  });

  it("signs out", async () => {
    const api = fakeApi({
      "GET /api/me": { body: AVERY },
      "GET /api/searches": { body: [] },
      "POST /api/logout": { status: 204 },
    });
    restore = api.restore;
    render(<App />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Sign out" }))[0]!);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/logout")).toBe(true);
  });
});

describe("sign-up and verification", () => {
  it("creates the account and asks the recruiter to check their email", async () => {
    const api = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/signup": { status: 201, body: { email: "avery@northwind.example", email_sent: true } },
      "POST /api/verify": { status: 202, body: { status: "sent" } },
    });
    restore = api.restore;
    at("/signup");
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Avery Chen" } });
    fireEvent.change(screen.getByLabelText("Work email"), { target: { value: "avery@northwind.example" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "long enough" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("heading", { name: "Check your email" })).toBeTruthy();
    expect(screen.getByText(/We sent a link to/)).toBeTruthy();
    expect(api.calls.find((c) => c.path === "/api/signup")?.body).toEqual({
      name: "Avery Chen",
      email: "avery@northwind.example",
      password: "long enough",
    });
    fireEvent.click(screen.getByRole("button", { name: "Send the link again" }));
    expect(await screen.findByText(/we sent it a new link/)).toBeTruthy();
    expect(api.calls.find((c) => c.path === "/api/verify")?.body).toEqual({ email: "avery@northwind.example" });
  });

  it("says so when the verification email couldn't be sent", async () => {
    restore = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/signup": { status: 201, body: { email: "avery@northwind.example", email_sent: false } },
    }).restore;
    at("/signup");
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Avery Chen" } });
    fireEvent.change(screen.getByLabelText("Work email"), { target: { value: "avery@northwind.example" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "long enough" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("heading", { name: "We couldn't send the email" })).toBeTruthy();
    expect(screen.queryByText(/We sent a link to/)).toBeNull();
    expect(screen.getByRole("button", { name: "Send the link again" })).toBeTruthy();
  });

  it("asks for the password before it confirms anything", async () => {
    const api = fakeApi({ "GET /api/me": SIGNED_OUT });
    restore = api.restore;
    at("/verify?token=abc");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Confirm your email" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Confirm email" }));
    expect(await screen.findByText("Enter your password.")).toBeTruthy();
    expect(api.calls.filter((c) => c.path === "/api/verify")).toEqual([]);
    expect(screen.getByRole("link", { name: "reset the password" })).toBeTruthy();
  });

  it("keeps the link working after a wrong password", async () => {
    let tries = 0;
    const api = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/verify": () => {
        tries += 1;
        return tries === 1
          ? problem(401, "wrong_password")
          : { body: AVERY };
      },
    });
    restore = api.restore;
    at("/verify?token=abc");
    render(<App />);
    await confirmWith("not it");
    expect(await screen.findByText("That password doesn't match this account.")).toBeTruthy();
    expect(window.location.search).toBe("?token=abc");
    await confirmWith("correct horse");
    expect(await screen.findByRole("heading", { name: "Your email is confirmed" })).toBeTruthy();
    expect(api.calls.filter((c) => c.path === "/api/verify").map((c) => c.body)).toEqual([
      { token: "abc", password: "not it" },
      { token: "abc", password: "correct horse" },
    ]);
  });

  it("verifies once, then offers sign-in when no session came back", async () => {
    const api = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/verify": { body: AVERY },
    });
    restore = api.restore;
    at("/verify?token=abc");
    render(<App />);
    await confirmWith("correct horse");
    expect(await screen.findByRole("heading", { name: "Your email is confirmed" })).toBeTruthy();
    expect(api.calls.filter((c) => c.path === "/api/verify")).toEqual([
      { method: "POST", path: "/api/verify", body: { token: "abc", password: "correct horse" } },
    ]);
    expect(window.location.search).toBe("");
  });

  it("sends an already confirmed address to sign in", async () => {
    restore = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/verify": problem(409, "already_verified"),
    }).restore;
    at("/verify?token=abc");
    render(<App />);
    await confirmWith("correct horse");
    expect(await screen.findByRole("heading", { name: "Your email is already confirmed" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Sign in" })).toBeTruthy();
    expect(window.location.search).toBe("");
  });

  it("goes straight to Today when verifying signs the recruiter in", async () => {
    let verified = false;
    restore = fakeApi({
      "GET /api/me": () => (verified ? { body: AVERY } : SIGNED_OUT),
      "POST /api/verify": () => {
        verified = true;
        return { body: AVERY };
      },
      "GET /api/searches": { body: [] },
    }).restore;
    at("/verify?token=abc");
    render(<App />);
    await confirmWith("correct horse");
    expect(await screen.findByRole("heading", { name: "What should we work on, Avery?" })).toBeTruthy();
  });

  it("explains a used verification link and sends a new one", async () => {
    const api = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/verify": (body) =>
        body && typeof body === "object" && "token" in body
          ? problem(400, "link_invalid")
          : { status: 202, body: { status: "sent" } },
    });
    restore = api.restore;
    at("/verify?token=old");
    render(<App />);
    await confirmWith("correct horse");
    expect(await screen.findByRole("heading", { name: "This link didn't work" })).toBeTruthy();
    expect(screen.getByText(/expired or was already used/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Send the link again" }));
    expect(await screen.findByText("Enter your email address.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "avery@northwind.example" } });
    fireEvent.click(screen.getByRole("button", { name: "Send the link again" }));
    expect(await screen.findByText(/we sent it a new link/)).toBeTruthy();
    expect(api.calls.filter((c) => c.path === "/api/verify").map((c) => c.body)).toEqual([
      { token: "old", password: "correct horse" },
      { email: "avery@northwind.example" },
    ]);
  });
});

describe("password reset", () => {
  it("asks for a link without saying whether the account exists", async () => {
    const api = fakeApi({ "GET /api/me": SIGNED_OUT, "POST /api/reset": { status: 202, body: { status: "sent" } } });
    restore = api.restore;
    at("/reset");
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "avery@northwind.example" } });
    fireEvent.click(screen.getByRole("button", { name: "Send the link" }));
    expect(await screen.findByText(/has a Parley account, we sent it a link/)).toBeTruthy();
    expect(api.calls.find((c) => c.path === "/api/reset")?.body).toEqual({ email: "avery@northwind.example" });
  });

  it("sets a new password from the link", async () => {
    const api = fakeApi({ "GET /api/me": SIGNED_OUT, "POST /api/reset": { body: AVERY } });
    restore = api.restore;
    at("/reset?token=t1");
    render(<App />);
    fireEvent.change(await screen.findByLabelText("New password"), { target: { value: "new password" } });
    fireEvent.change(screen.getByLabelText("Type it again"), { target: { value: "new passwort" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("The two passwords don't match.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Type it again"), { target: { value: "new password" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("heading", { name: "Your password is changed" })).toBeTruthy();
    expect(api.calls.find((c) => c.path === "/api/reset")?.body).toEqual({ token: "t1", password: "new password" });
  });

  it("offers a new link when the reset link has expired", async () => {
    restore = fakeApi({
      "GET /api/me": SIGNED_OUT,
      "POST /api/reset": problem(400, "link_invalid"),
    }).restore;
    at("/reset?token=old");
    render(<App />);
    fireEvent.change(await screen.findByLabelText("New password"), { target: { value: "new password" } });
    fireEvent.change(screen.getByLabelText("Type it again"), { target: { value: "new password" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    await waitFor(() => expect(screen.getByRole("link", { name: "Ask for a new link" })).toBeTruthy());
  });
});
