import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { resetSearches } from "@/lib/searches";
import { AVERY, failure, fakeApi } from "@/test/fakeApi";
import { fakeDevAuth, fakeNeonAuth, WRONG_CODE } from "@/test/fakeAuth";

import { App } from "./App";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;

const SIGNED_OUT = failure(401, {
    detail: { code: "unauthenticated", message: "Please sign in to continue." },
});

function at(path: string) {
    window.history.replaceState(null, "", path);
}

function signedIn() {
    undo = fakeDevAuth({ signedIn: true }).restore;
}

beforeEach(() => {
    resetSearches();
    localStorage.clear();
});

afterEach(() => {
    cleanup();
    restore?.();
    undo?.();
    restore = undefined;
    undo = undefined;
    vi.useRealTimers();
    at("/");
});

describe("the session gate", () => {
    it("sends old /v2 links to the same page, open to search engines, without calling the API", async () => {
        undo = fakeNeonAuth().restore;
        const api = fakeApi({});
        restore = api.restore;
        at("/v2/pricing");
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "One plan with everything in it" }),
        ).toBeTruthy();
        expect(window.location.pathname).toBe("/pricing");
        expect(document.querySelector('meta[name="robots"]')).toBeNull();
        expect(api.calls).toEqual([]);
    });

    it("sends a signed-in recruiter away from sign in, to the page they asked for", async () => {
        signedIn();
        restore = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
            "GET /api/settings": { body: AVERY.rules },
        }).restore;
        at("/signin?next=%2Fsettings");
        render(<App />);
        expect(await screen.findByRole("heading", { name: "Settings" })).toBeTruthy();
        expect(window.location.pathname).toBe("/settings");
    });
});

describe("sign-in with a password", () => {
    function signInWith() {
        const auth = fakeNeonAuth();
        undo = auth.restore;
        const api = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
            "GET /api/settings": { body: AVERY.rules },
        });
        restore = api.restore;
        return { auth, api };
    }

    it("checks the address and the password before calling the API", async () => {
        const { auth } = signInWith();
        at("/signin");
        render(<App />);
        fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));
        expect(await screen.findByText("Enter your email address.")).toBeTruthy();
        expect(screen.getByText("Enter your password.")).toBeTruthy();
        expect(auth.log.calls).toEqual([]);
    });

    it("emails a code instead, checks it, and signs in with it", async () => {
        const { auth } = signInWith();
        at("/signin");
        render(<App />);
        fireEvent.click(await screen.findByRole("button", { name: "Email me a code instead" }));
        expect(await screen.findByText("Enter your email address.")).toBeTruthy();
        // No password is needed for a code.
        expect(screen.queryByText("Enter your password.")).toBeNull();
        fireEvent.change(screen.getByLabelText("Email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Email me a code instead" }));
        expect(await screen.findByRole("heading", { name: "Check your email" })).toBeTruthy();
        expect(screen.getByText("avery@northwind.example")).toBeTruthy();
        expect(screen.getByLabelText("Code").getAttribute("autocomplete")).toBe("one-time-code");
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(await screen.findByText("Enter the code from the email.")).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Code"), { target: { value: "12" } });
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(await screen.findByText("The code has 6 digits.")).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Code"), { target: { value: "000000" } });
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect((await screen.findByRole("alert")).textContent).toBe(WRONG_CODE);
        fireEvent.change(screen.getByLabelText("Code"), { target: { value: "123 456" } });
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        expect(auth.log.calls.map((c) => c.method)).toEqual([
            "sendCode",
            "signInWithCode",
            "signInWithCode",
        ]);
    });

    it("waits before another code can be sent, then sends one", async () => {
        const { auth } = signInWith();
        at("/signin");
        vi.useFakeTimers({ shouldAdvanceTime: true });
        render(<App />);
        fireEvent.change(await screen.findByLabelText("Email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Email me a code instead" }));
        const wait = await screen.findByRole<HTMLButtonElement>("button", {
            name: /^Send a new code in \d+s$/,
        });
        expect(wait.disabled).toBe(true);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(31_000);
        });
        fireEvent.click(await screen.findByRole("button", { name: "Send a new code" }));
        expect(
            await screen.findByText("A new code is on its way to avery@northwind.example."),
        ).toBeTruthy();
        expect(auth.log.calls.map((c) => c.method)).toEqual(["sendCode", "sendCode"]);
    });

    it("tries the API again without reusing a code that already signed in", async () => {
        const auth = fakeNeonAuth();
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": {
                status: 503,
                body: { detail: { code: "database_unavailable", message: "x" } },
            },
        }).restore;
        at("/signin");
        render(<App />);
        fireEvent.change(await screen.findByLabelText("Email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Email me a code instead" }));
        fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect((await screen.findByRole("alert")).textContent).toBe(
            "Parley can't reach its database right now. Try again in a minute.",
        );
        restore();
        restore = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
        }).restore;
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        expect(auth.log.calls.filter((c) => c.method === "signInWithCode")).toHaveLength(1);
    });

    it("lets Google be tried again when the browser brings the page back from its cache", async () => {
        const auth = fakeNeonAuth();
        undo = auth.restore;
        restore = fakeApi({}).restore;
        at("/signin");
        render(<App />);
        const google = await screen.findByRole("button", { name: "Continue with Google" });
        fireEvent.click(google);
        await waitFor(() => {
            expect(google.getAttribute("aria-busy")).toBe("true");
        });
        act(() => {
            window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
        });
        expect(google.getAttribute("aria-busy")).toBeNull();
        expect(google.hasAttribute("disabled")).toBe(false);
    });
});

describe("sign-up with a password", () => {
    it("sends a new confirmation code by signing in with the password again", async () => {
        const auth = fakeNeonAuth({ unverified: true });
        undo = auth.restore;
        restore = fakeApi({}).restore;
        at("/signup");
        vi.useFakeTimers({ shouldAdvanceTime: true });
        render(<App />);
        fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Avery Chen" } });
        fireEvent.change(screen.getByLabelText("Work email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse" } });
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        await screen.findByRole("heading", { name: "Check your email" });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(31_000);
        });
        fireEvent.click(await screen.findByRole("button", { name: "Send a new code" }));
        expect(
            await screen.findByText("A new code is on its way to avery@northwind.example."),
        ).toBeTruthy();
        expect(auth.log.calls[1]).toEqual({
            method: "signIn",
            args: { email: "avery@northwind.example", password: "correct horse" },
        });
    });
});

describe("sign-up, reloaded on the code step", () => {
    async function toCodeStep() {
        fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Avery Chen" } });
        fireEvent.change(screen.getByLabelText("Work email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse" } });
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        await screen.findByRole("heading", { name: "Check your email" });
    }

    it("comes back to the code step with the address and the countdown, and the code signs in", async () => {
        const auth = fakeNeonAuth({ unverified: true });
        undo = auth.restore;
        restore = fakeApi({}).restore;
        at("/signup");
        const first = render(<App />);
        await toCodeStep();
        first.unmount();

        render(<App />);
        expect(await screen.findByRole("heading", { name: "Check your email" })).toBeTruthy();
        expect(screen.getByText("avery@northwind.example")).toBeTruthy();
        expect(screen.getByRole("button", { name: /^Send a new code in \d+s$/ })).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Code"), { target: { value: "123456" } });
        fireEvent.click(screen.getByRole("button", { name: "Create account" }));
        await waitFor(() => {
            expect(auth.log.calls.at(-1)).toEqual({
                method: "verifyEmail",
                args: { email: "avery@northwind.example", code: "123456" },
            });
        });
        expect(sessionStorage.getItem("parley.auth.code.signup")).toBeNull();
    });

    it("asks for the password on the code step to send a new code, and never signs up again", async () => {
        const auth = fakeNeonAuth({ unverified: true });
        undo = auth.restore;
        restore = fakeApi({}).restore;
        at("/signup");
        vi.useFakeTimers({ shouldAdvanceTime: true });
        const first = render(<App />);
        await toCodeStep();
        first.unmount();

        render(<App />);
        await screen.findByRole("heading", { name: "Check your email" });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(31_000);
        });
        await askedForThePasswordAndResent(auth.log);
        expect(auth.log.calls.filter((c) => c.method === "signUp")).toHaveLength(1);
    });
});

/** On the code step after a reload: Send a new code asks for the password there, and with it
    sends a new confirmation code by signing in, staying on the code step. */
async function askedForThePasswordAndResent(log: { calls: { method: string; args: unknown }[] }) {
    fireEvent.click(await screen.findByRole("button", { name: "Send a new code" }));
    expect(await screen.findByText("Enter your password and we'll send a new code.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Check your email" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Send a new code" }));
    expect(await screen.findByText("Enter your password.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse" } });
    fireEvent.click(screen.getByRole("button", { name: "Send a new code" }));
    expect(
        await screen.findByText("A new code is on its way to avery@northwind.example."),
    ).toBeTruthy();
    expect(log.calls.at(-1)).toEqual({
        method: "signIn",
        args: { email: "avery@northwind.example", password: "correct horse" },
    });
    expect(screen.getByRole("heading", { name: "Check your email" })).toBeTruthy();
    expect(screen.queryByLabelText("Password")).toBeNull();
    expect(screen.getByLabelText("Code")).toBeTruthy();
}

describe("a password reset, reloaded on the confirmation code step", () => {
    it("asks for the password on the code step to send a new confirmation code", async () => {
        const auth = fakeNeonAuth({ unverified: true });
        undo = auth.restore;
        restore = fakeApi({}).restore;
        // resetPassword answered `verify` (the address was never confirmed), then the page reloaded.
        sessionStorage.setItem(
            "parley.auth.code.reset",
            JSON.stringify({
                purpose: "verify",
                email: "avery@northwind.example",
                name: "",
                sentAt: Date.now() - 60_000,
            }),
        );
        at("/reset-password");
        render(<App />);
        await screen.findByRole("heading", { name: "Check your email" });
        await askedForThePasswordAndResent(auth.log);
        expect(auth.log.calls.filter((c) => c.method === "requestReset")).toEqual([]);
    });
});

describe("the dev sign-in", () => {
    it("signs in through the production screens on the dev issuer, with any password or code", async () => {
        const auth = fakeDevAuth();
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
        }).restore;
        at("/signin");
        render(<App />);
        expect(await screen.findByLabelText("Email")).toBeTruthy();
        // The sign-in form itself carries no local-build hint; the code step does.
        expect(screen.queryByText("Local build: any password signs you in.")).toBeNull();
        fireEvent.change(screen.getByLabelText("Email"), {
            target: { value: "riley.park@acme.example" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Email me a code instead" }));
        expect(await screen.findByText(/no email is sent/)).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Code"), { target: { value: "123456" } });
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        expect(auth.log.calls).toEqual([
            { method: "signInAs", args: { email: "riley.park@acme.example", name: "Riley Park" } },
        ]);
    });

    it("says when the demo accounts can't be loaded, and still signs in by address", async () => {
        const auth = fakeDevAuth({ accountsFail: true });
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
        }).restore;
        at("/signin?demo");
        render(<App />);
        const dialog = await screen.findByRole("dialog", { name: "Demo accounts" });
        expect((await within(dialog).findByRole("alert")).textContent).toBe(
            "The demo accounts couldn't be loaded. You can still sign in with another address below.",
        );
        expect(within(dialog).queryByText("Loading the demo accounts")).toBeNull();
        expect(within(dialog).getByLabelText("Work email")).toBeTruthy();
    });

    it("tries the demo accounts again when the dialog reopens after they failed to load", async () => {
        const options = { accountsFail: true };
        const auth = fakeDevAuth(options);
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
        }).restore;
        at("/signin?demo");
        render(<App />);
        const dialog = await screen.findByRole("dialog", { name: "Demo accounts" });
        expect(await within(dialog).findByRole("alert")).toBeTruthy();
        fireEvent.keyDown(document.activeElement ?? window, { key: "Escape" });
        await waitFor(() => {
            expect(screen.queryByRole("dialog", { name: "Demo accounts" })).toBeNull();
        });
        options.accountsFail = false;
        for (const key of "demo") fireEvent.keyDown(window, { key });
        expect(await screen.findByRole("button", { name: "Sign in as Avery Chen" })).toBeTruthy();
        expect(screen.queryByRole("alert")).toBeNull();
    });

    it("shows why the dev issuer refused", async () => {
        undo = fakeDevAuth({
            fail: "The API isn't running its dev issuer. Start it with AUTH_DEV_ISSUER=true.",
        }).restore;
        restore = fakeApi({}).restore;
        at("/signup");
        render(<App />);
        fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Riley Park" } });
        fireEvent.change(screen.getByLabelText("Work email"), {
            target: { value: "riley@acme.example" },
        });
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "any password" } });
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
        fireEvent.click(screen.getByRole("button", { name: "Create account" }));
        expect((await screen.findByRole("alert")).textContent).toMatch(/dev issuer/);
    });
});
