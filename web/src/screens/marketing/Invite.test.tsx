import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/App";
import { fakeNeonAuth } from "@/test/fakeAuth";
import { fakeApi } from "@/test/fakeApi";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;

function at(path: string) {
  window.history.replaceState(null, "", path);
}

function answer(label: RegExp, value: string) {
  const field = screen.getByLabelText(label);
  fireEvent.change(field, { target: { value } });
  // Enter: the textarea handles it itself, an input submits its form.
  if (field.tagName === "TEXTAREA") fireEvent.keyDown(field, { key: "Enter" });
  else fireEvent.submit(field.closest("form")!);
}

beforeEach(() => {
  vi.stubEnv("VITE_OPEN_SIGNUP", "false");
  undo = fakeNeonAuth().restore;
});

afterEach(() => {
  cleanup();
  restore?.();
  undo?.();
  restore = undefined;
  at("/");
});

describe("invite-only sign-up", () => {
  it("asks for an invite instead of a trial, and sends /signup to the form", async () => {
    restore = fakeApi({}).restore;
    render(<App />);
    expect(
      await screen.findByRole("heading", {
        name: "Agentic recruiting, under your rules.",
      }),
    ).toBeTruthy();
    expect(screen.queryByText(/day trial/)).toBeNull();
    const asks = screen.getAllByRole("link", { name: "Request an invite" });
    expect(asks.length).toBeGreaterThanOrEqual(3);
    expect(asks.every((a) => a.getAttribute("href") === "/invite")).toBe(true);
    // Sign in stays.
    expect(
      screen.getAllByRole("link", { name: "Sign in" }).length,
    ).toBeGreaterThan(0);
    cleanup();
    at("/signup");
    render(<App />);
    expect(await screen.findByLabelText(/What's your work email/)).toBeTruthy();
    expect(window.location.pathname).toBe("/invite");
  });

  it("opens the sign-up form from an invite link", async () => {
    restore = fakeApi({}).restore;
    at("/signup?email=riley%40northwind.example");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Create your account" })).toBeTruthy();
    expect(window.location.pathname).toBe("/signup");
  });

  it("walks through the questions and sends the answers", async () => {
    const api = fakeApi({
      "POST /api/invites": { status: 202, body: { ok: true } },
    });
    restore = api.restore;
    at("/invite");
    render(<App />);
    await screen.findByLabelText(/What's your work email/);
    answer(/What's your work email/, "not-an-email");
    expect(screen.getByRole("alert").textContent).toBe(
      "Enter a valid email address.",
    );
    answer(/What's your work email/, "riley@northwind.example");
    answer(/And your name/, "Riley Morgan");
    answer(/Where do you work/, "Northwind");
    answer(/What roles are you hiring for/, "Backend engineers");
    fireEvent.click(screen.getByRole("radio", { name: /3 to 10/ }));
    expect(
      await screen.findByText("Thanks, Riley. Your request is in."),
    ).toBeTruthy();
    expect(
      api.calls.filter((c) => c.path === "/api/invites").map((c) => c.body),
    ).toEqual([
      {
        email: "riley@northwind.example",
        name: "Riley Morgan",
        company: "Northwind",
        hiring: "Backend engineers",
        volume: "3-10",
        website: "",
      },
    ]);
  });

  it("lets the person go back, and says so when sending fails", async () => {
    restore = fakeApi({
      "POST /api/invites": {
        status: 503,
        body: { detail: { code: "unavailable", message: "Down." } },
      },
    }).restore;
    at("/invite");
    render(<App />);
    await screen.findByLabelText(/What's your work email/);
    answer(/What's your work email/, "sam@example.com");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(
      (screen.getByLabelText(/What's your work email/) as HTMLInputElement)
        .value,
    ).toBe("sam@example.com");
    fireEvent.submit(
      screen.getByLabelText(/What's your work email/).closest("form")!,
    );
    answer(/And your name/, "Sam");
    answer(/Where do you work/, "");
    answer(/What roles are you hiring for/, "");
    fireEvent.click(screen.getByRole("button", { name: "Skip and send" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByText(/Your request is in/)).toBeNull();
  });
});
