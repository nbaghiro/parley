import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { resetSearches } from "@/lib/searches";
import { ACCOUNT_EXISTS } from "@/screens/auth/PasswordAuth";
import { PLAN_BRIEF } from "@/test/cards";
import { AVERY, failure, fakeApi } from "@/test/fakeApi";
import {
    fakeDevAuth,
    fakeNeonAuth,
    TEST_ACCOUNTS,
    WRONG_CODE,
    WRONG_PASSWORD,
} from "@/test/fakeAuth";
import { must } from "@/test/must";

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
    it("shows the marketing page to a signed-out visitor at /, linked to and from sign in", async () => {
        undo = fakeNeonAuth().restore;
        const api = fakeApi({});
        restore = api.restore;
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "Agentic recruiting, under your rules." }),
        ).toBeTruthy();
        expect(window.location.pathname).toBe("/");
        fireEvent.click(must(screen.getAllByRole("link", { name: "Sign in" })[0]));
        expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
        fireEvent.click(screen.getByRole("link", { name: "Parley home" }));
        expect(
            await screen.findByRole("heading", { name: "Agentic recruiting, under your rules." }),
        ).toBeTruthy();
        // Without a session nothing asks the API who is signed in.
        expect(api.calls).toEqual([]);
    });

    it("opens the public pages without a session, and moves between them from the header and footer", async () => {
        undo = fakeNeonAuth().restore;
        const api = fakeApi({});
        restore = api.restore;
        at("/pricing");
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "One plan with everything in it" }),
        ).toBeTruthy();
        expect(screen.getByText("$99")).toBeTruthy();
        fireEvent.click(
            must(
                screen
                    .getByRole("navigation", { name: "Main" })
                    .querySelector('a[href="/security"]'),
            ),
        );
        expect(
            await screen.findByRole("heading", {
                name: "How Parley handles your accounts and your candidates",
            }),
        ).toBeTruthy();
        fireEvent.click(
            must(
                screen
                    .getByRole("navigation", { name: "Company" })
                    .querySelector('a[href="/privacy"]'),
            ),
        );
        expect(
            await screen.findByRole("heading", { name: "Privacy Policy", level: 1 }),
        ).toBeTruthy();
        expect(screen.getByText(/Limited Use requirements/)).toBeTruthy();
        fireEvent.click(
            must(
                screen
                    .getByRole("navigation", { name: "Company" })
                    .querySelector('a[href="/terms"]'),
            ),
        );
        expect(
            await screen.findByRole("heading", { name: "Terms of Service", level: 1 }),
        ).toBeTruthy();
        expect(api.calls).toEqual([]);
    });

    it("serves the home page at / for search engines, and sends old /v2 links to the same page", async () => {
        undo = fakeNeonAuth().restore;
        const api = fakeApi({});
        restore = api.restore;
        at("/v2/pricing");
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "One plan with everything in it" }),
        ).toBeTruthy();
        expect(window.location.pathname).toBe("/pricing");
        fireEvent.click(screen.getByRole("link", { name: "Parley home" }));
        expect(
            await screen.findByRole("heading", { name: "Agentic recruiting, under your rules." }),
        ).toBeTruthy();
        expect(
            must(screen.getAllByRole("link", { name: /Start your \d+-day trial/ })[0]).getAttribute(
                "href",
            ),
        ).toBe("/signup");
        expect(document.querySelector('meta[name="robots"]')).toBeNull();
        expect(api.calls).toEqual([]);
    });

    it("sends a signed-out visitor to sign in and remembers the page", async () => {
        undo = fakeNeonAuth().restore;
        restore = fakeApi({}).restore;
        at("/settings");
        render(<App />);
        expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
        expect(window.location.pathname + window.location.search).toBe("/signin?next=%2Fsettings");
    });

    it("shows sign in on its landscape, linking to sign up", async () => {
        undo = fakeNeonAuth().restore;
        restore = fakeApi({}).restore;
        at("/signin");
        render(<App />);
        expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
        expect(document.querySelector(".mx-auth")).toBeTruthy();
        expect(screen.getByRole("link", { name: "Parley home" }).getAttribute("href")).toBe("/");
        fireEvent.click(screen.getByRole("link", { name: "Create an account" }));
        expect(await screen.findByRole("heading", { name: "Create your account" })).toBeTruthy();
        expect(document.querySelector(".mx-auth")).toBeTruthy();
    });

    it("treats a token the API refuses as signed out", async () => {
        signedIn();
        restore = fakeApi({ "GET /api/me": SIGNED_OUT }).restore;
        at("/settings");
        render(<App />);
        expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    });

    it("says when the API can't be reached", async () => {
        signedIn();
        restore = fakeApi({
            "GET /api/me": { status: 502 },
            "GET /api/health": { status: 502 },
        }).restore;
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "Parley can't reach its server" }),
        ).toBeTruthy();
    });

    it("shows the offline page, not sign in, when the API fails with a 500", async () => {
        signedIn();
        restore = fakeApi({
            "GET /api/me": { status: 500, body: "Internal Server Error" },
            "GET /api/health": {
                status: 503,
                body: { status: "degraded", database: "unreachable" },
            },
        }).restore;
        at("/settings");
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "Parley can't reach its server" }),
        ).toBeTruthy();
        expect(
            await screen.findByText(
                "The API can't reach Postgres. Start it with make up, then reload.",
            ),
        ).toBeTruthy();
        expect(window.location.pathname).toBe("/settings");
    });

    it("says sign-in is unavailable when the API can't check the token, and tries again", async () => {
        signedIn();
        const unavailable = failure(503, {
            detail: {
                code: "auth_unavailable",
                message: "Sign-in is unavailable right now. Please try again shortly.",
            },
        });
        const api = fakeApi({ "GET /api/me": unavailable });
        restore = api.restore;
        at("/settings");
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "Sign-in is unavailable right now" }),
        ).toBeTruthy();
        expect(screen.queryByRole("heading", { name: "Parley can't reach its server" })).toBeNull();
        expect(window.location.pathname).toBe("/settings");
        // Nothing asks /api/health, whose "the API is answering again" would contradict the page.
        expect(api.calls.some((c) => c.path === "/api/health")).toBe(false);
        restore();
        restore = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
            "GET /api/settings": { body: AVERY.rules },
        }).restore;
        fireEvent.click(screen.getByRole("button", { name: "Try again" }));
        expect(await screen.findByRole("heading", { name: "Settings" })).toBeTruthy();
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
    function signInWith(options: Parameters<typeof fakeNeonAuth>[0] = {}) {
        const auth = fakeNeonAuth(options);
        undo = auth.restore;
        const api = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
            "GET /api/settings": { body: AVERY.rules },
        });
        restore = api.restore;
        return { auth, api };
    }

    async function fill(email: string, password: string) {
        fireEvent.change(await screen.findByLabelText("Email"), { target: { value: email } });
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
    }

    it("signs in with email and password and lands on the page that was asked for", async () => {
        const { auth, api } = signInWith();
        at("/signin?next=%2Fsettings");
        render(<App />);
        const email = await screen.findByLabelText("Email");
        expect(email.getAttribute("autocomplete")).toBe("email");
        expect(screen.getByLabelText("Password").getAttribute("autocomplete")).toBe(
            "current-password",
        );
        await fill(" avery@northwind.example ", "correct horse");
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

        expect(await screen.findByRole("heading", { name: "Settings" })).toBeTruthy();
        expect(window.location.pathname).toBe("/settings");
        expect(auth.log.calls).toEqual([
            {
                method: "signIn",
                args: { email: "avery@northwind.example", password: "correct horse" },
            },
        ]);
        // The session is the cookie, so nothing adds a bearer header.
        expect(api.calls.find((c) => c.path === "/api/me")?.headers.authorization).toBeUndefined();
    });

    it("checks the address and the password before calling the API", async () => {
        const { auth } = signInWith();
        at("/signin");
        render(<App />);
        fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));
        expect(await screen.findByText("Enter your email address.")).toBeTruthy();
        expect(screen.getByText("Enter your password.")).toBeTruthy();
        expect(auth.log.calls).toEqual([]);
    });

    it("explains a wrong password, and the right one still works", async () => {
        signInWith();
        at("/signin");
        render(<App />);
        await fill("avery@northwind.example", "wrong one");
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect((await screen.findByRole("alert")).textContent).toBe(WRONG_PASSWORD);
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse" } });
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
    });

    it("sends an address that was never confirmed to the code step, and confirms it", async () => {
        const { auth } = signInWith({ unverified: true });
        at("/signin");
        render(<App />);
        await fill("avery@northwind.example", "correct horse");
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(await screen.findByRole("heading", { name: "Check your email" })).toBeTruthy();
        expect(screen.getByText(/This address hasn't been confirmed yet\./)).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Code"), { target: { value: "123456" } });
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        expect(auth.log.calls[1]).toEqual({
            method: "verifyEmail",
            args: { email: "avery@northwind.example", code: "123456" },
        });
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

    it("goes back to change the address", async () => {
        signInWith();
        at("/signin");
        render(<App />);
        fireEvent.change(await screen.findByLabelText("Email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Email me a code instead" }));
        fireEvent.click(await screen.findByRole("button", { name: "Use a different email" }));
        expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
        expect(screen.getByLabelText<HTMLInputElement>("Email").value).toBe(
            "avery@northwind.example",
        );
    });

    it("shows why a code couldn't be sent", async () => {
        signInWith({ sendFails: "Too many attempts. Wait a few minutes, then try again." });
        at("/signin");
        render(<App />);
        fireEvent.change(await screen.findByLabelText("Email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Email me a code instead" }));
        expect((await screen.findByRole("alert")).textContent).toBe(
            "Too many attempts. Wait a few minutes, then try again.",
        );
        expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
    });

    it("says so when the session opens but the API refuses it", async () => {
        const auth = fakeNeonAuth();
        undo = auth.restore;
        restore = fakeApi({ "GET /api/me": SIGNED_OUT }).restore;
        at("/signin");
        render(<App />);
        await fill("avery@northwind.example", "correct horse");
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect((await screen.findByRole("alert")).textContent).toMatch(
            /^You're signed in, but Parley's server didn't accept/,
        );
    });

    it("shows the API's reason when it can't check sign-in after a code", async () => {
        undo = fakeNeonAuth().restore;
        restore = fakeApi({
            "GET /api/me": {
                status: 503,
                body: {
                    detail: {
                        code: "auth_unavailable",
                        message: "Sign-in is unavailable right now. Please try again shortly.",
                    },
                },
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
            "Sign-in is unavailable right now. Try again in a minute.",
        );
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

    it("starts Google sign-in with the page to come back to", async () => {
        const auth = fakeNeonAuth();
        undo = auth.restore;
        restore = fakeApi({}).restore;
        at("/signin?next=%2Fsettings");
        render(<App />);
        fireEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
        await waitFor(() => {
            expect(auth.log.calls).toEqual([{ method: "google", args: "/settings" }]);
        });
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

    it("explains a Google sign-in that came back without a session", async () => {
        undo = fakeNeonAuth().restore;
        restore = fakeApi({}).restore;
        at("/signin?error=google_cancelled");
        render(<App />);
        expect((await screen.findByRole("alert")).textContent).toBe(
            "Google sign-in was cancelled. Try again, or sign in with your email.",
        );
    });

    it("links to Forgot password with the address typed so far", async () => {
        signInWith();
        at("/signin?next=%2Fsettings");
        render(<App />);
        fireEvent.change(await screen.findByLabelText("Email"), {
            target: { value: "avery@northwind.example" },
        });
        const forgot = screen.getByRole("link", { name: "Forgot password?" });
        expect(forgot.getAttribute("href")).toBe(
            "/reset-password?email=avery%40northwind.example&next=%2Fsettings",
        );
        fireEvent.click(forgot);
        expect(await screen.findByRole("heading", { name: "Reset your password" })).toBeTruthy();
        expect(screen.getByLabelText<HTMLInputElement>("Email").value).toBe(
            "avery@northwind.example",
        );
    });
});

describe("sign-up with a password", () => {
    it("asks for a name, an address and a password, then confirms the address with the code", async () => {
        const auth = fakeNeonAuth();
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
        }).restore;
        at("/signup");
        render(<App />);
        expect(await screen.findByRole("heading", { name: "Create your account" })).toBeTruthy();
        expect(screen.getByLabelText("Password").getAttribute("autocomplete")).toBe("new-password");
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        expect(await screen.findByText(/^Enter your name/)).toBeTruthy();
        expect(screen.getByText("Choose a password.")).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Avery Chen" } });
        fireEvent.change(screen.getByLabelText("Work email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "short" } });
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        expect(await screen.findByText("Use at least 8 characters.")).toBeTruthy();
        expect(auth.log.calls).toEqual([]);
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse" } });
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
        fireEvent.click(screen.getByRole("button", { name: "Create account" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        expect(auth.log.calls).toEqual([
            {
                method: "signUp",
                args: {
                    name: "Avery Chen",
                    email: "avery@northwind.example",
                    password: "correct horse",
                },
            },
            { method: "verifyEmail", args: { email: "avery@northwind.example", code: "123456" } },
        ]);
    });

    it("sends an address that already has an account to sign in, keeping it", async () => {
        const auth = fakeNeonAuth({ signUp: "sign-in" });
        undo = auth.restore;
        restore = fakeApi({}).restore;
        at("/signup?next=%2Fsettings");
        render(<App />);
        fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Avery Chen" } });
        fireEvent.change(screen.getByLabelText("Work email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse" } });
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
        expect(screen.getByText(ACCOUNT_EXISTS)).toBeTruthy();
        expect(screen.getByLabelText<HTMLInputElement>("Email").value).toBe(
            "avery@northwind.example",
        );
        expect(new URLSearchParams(window.location.search).get("next")).toBe("/settings");
    });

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

describe("resetting a password", () => {
    it("emails a code, then sets the new password with it and signs in", async () => {
        const auth = fakeNeonAuth();
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
        }).restore;
        at("/reset-password");
        render(<App />);
        expect(await screen.findByRole("heading", { name: "Reset your password" })).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Continue with Google" })).toBeNull();
        fireEvent.change(screen.getByLabelText("Email"), {
            target: { value: "avery@northwind.example" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
        expect(await screen.findByRole("heading", { name: "Check your email" })).toBeTruthy();
        expect(screen.getByLabelText("New password").getAttribute("autocomplete")).toBe(
            "new-password",
        );
        fireEvent.change(screen.getByLabelText("Code"), { target: { value: "123456" } });
        fireEvent.click(screen.getByRole("button", { name: "Set password and sign in" }));
        expect(await screen.findByText("Choose a password.")).toBeTruthy();
        fireEvent.change(screen.getByLabelText("New password"), {
            target: { value: "a new password" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Set password and sign in" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        expect(auth.log.calls).toEqual([
            { method: "requestReset", args: "avery@northwind.example" },
            {
                method: "resetPassword",
                args: {
                    email: "avery@northwind.example",
                    code: "123456",
                    password: "a new password",
                },
            },
        ]);
    });
});

describe("the dev sign-in", () => {
    it("shows the production screens, with the demo accounts behind a shortcut", async () => {
        const auth = fakeDevAuth();
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
        }).restore;
        at("/signin");
        render(<App />);
        expect(await screen.findByRole("button", { name: /Continue with Google/ })).toBeTruthy();
        expect(screen.queryByRole("heading", { name: "Demo accounts" })).toBeNull();
        for (const key of "demo") fireEvent.keyDown(window, { key });
        expect(await screen.findByRole("heading", { name: "Demo accounts" })).toBeTruthy();
        fireEvent.keyDown(document.activeElement ?? window, { key: "Escape" });
        await waitFor(() => {
            expect(screen.queryByRole("heading", { name: "Demo accounts" })).toBeNull();
        });
        fireEvent.keyDown(window, { key: "Î", code: "KeyD", altKey: true, shiftKey: true });
        expect(await screen.findByRole("heading", { name: "Demo accounts" })).toBeTruthy();
    });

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

    it("lists the demo accounts and signs in as one", async () => {
        const auth = fakeDevAuth();
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
        }).restore;
        at("/signin?demo");
        render(<App />);
        expect(await screen.findByRole("heading", { name: "Demo accounts" })).toBeTruthy();
        fireEvent.click(await screen.findByRole("button", { name: "Sign in as Avery Chen" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        expect(auth.log.calls).toEqual([{ method: "signInAs", args: TEST_ACCOUNTS[0] }]);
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

    it("opens the recruiter's only search when it's still being set up", async () => {
        const auth = fakeDevAuth();
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": {
                body: [
                    {
                        id: "s1",
                        title: "Senior Backend Engineer, Payments",
                        status: "draft",
                        needs: 0,
                        status_line: "Draft",
                    },
                ],
            },
            "GET /api/searches/s1": {
                body: {
                    id: "s1",
                    title: "Senior Backend Engineer, Payments",
                    status: "draft",
                    closed_reason: null,
                    brief: PLAN_BRIEF,
                    rules: {
                        autonomy: null,
                        target: null,
                        sequence: null,
                        answers: null,
                        handoff: null,
                        credits: null,
                    },
                    effective: AVERY.rules,
                    pipeline: {
                        found: 0,
                        approved: 0,
                        contacted: 0,
                        replied: 0,
                        interested: 0,
                        handed_off: 0,
                        skipped: 0,
                        declined: 0,
                        in_outreach: 0,
                    },
                    next_step: null,
                    status_line: "Draft · not started",
                    needs: 0,
                    started_at: null,
                    closed_at: null,
                    created_at: "2026-11-27T10:00:00Z",
                },
            },
            "GET /api/turns": { body: { turns: [], before: null } },
        }).restore;
        at("/signin?demo");
        render(<App />);
        fireEvent.click(await screen.findByRole("button", { name: "Sign in as Sam Patel" }));
        expect(
            await screen.findByRole("heading", { name: "Senior Backend Engineer, Payments" }),
        ).toBeTruthy();
        expect(window.location.pathname).toBe("/searches/s1");
        // The status line sits in the menu under the title in the top bar.
        fireEvent.click(must(document.querySelector("header button[aria-expanded]")));
        expect(await screen.findByText("Draft · not started")).toBeTruthy();
    });

    it("signs in as any other address after checking it", async () => {
        const auth = fakeDevAuth();
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": () => (auth.log.signedIn ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
        }).restore;
        at("/signin?demo");
        render(<App />);
        fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));
        expect(await screen.findByText(/^Enter your name/)).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Riley Park" } });
        fireEvent.change(screen.getByLabelText("Work email"), {
            target: { value: "riley@acme.example" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        expect(auth.log.calls).toEqual([
            { method: "signInAs", args: { email: "riley@acme.example", name: "Riley Park" } },
        ]);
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

describe("the shell", () => {
    it("opens Today with the question, the sidebar and what needs you", async () => {
        signedIn();
        restore = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": {
                body: [
                    {
                        id: "s1",
                        title: "Senior Backend Engineer",
                        status: "running",
                        needs: 3,
                        status_line: "Running",
                    },
                    {
                        id: "s2",
                        title: "Data Engineer",
                        status: "paused",
                        needs: 0,
                        status_line: "Paused",
                    },
                ],
            },
        }).restore;
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        const sidebar = screen.getByRole("complementary", { name: "Sidebar" });
        expect(sidebar.textContent).toContain("Senior Backend Engineer");
        expect(sidebar.textContent).toContain("Data Engineer");
        expect(await screen.findByText("3 need you")).toBeTruthy();
        expect(
            screen.getByText(
                "You approve each person and their intro. Follow-ups send on schedule",
            ),
        ).toBeTruthy();
        // Each search says whether it's running or paused in words, never a coloured dot.
        expect(within(sidebar).getByTitle("Running")).toBeTruthy();
        expect(within(sidebar).getByTitle("Paused")).toBeTruthy();
        for (const name of ["Today", "Needs you", "People", "Activity", "Ground rules"]) {
            expect(
                within(sidebar).getAllByRole("link", { name: new RegExp(`^${name}`) }).length,
            ).toBeGreaterThan(0);
        }
    });

    it("takes a signed-in user from the app's logo to the site, and back with Open Parley", async () => {
        signedIn();
        restore = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
        }).restore;
        render(<App />);
        await screen.findByRole("heading", { name: "What should we work on, Avery?" });
        fireEvent.click(screen.getByRole("link", { name: "Parley home page" }));
        expect(
            await screen.findByRole("heading", { name: "Agentic recruiting, under your rules." }),
        ).toBeTruthy();
        expect(window.location.pathname).toBe("/home");
        // On the site, the logo stays on the site and Open Parley goes back to Today.
        expect(screen.getByRole("link", { name: "Parley home" }).getAttribute("href")).toBe(
            "/home",
        );
        fireEvent.click(screen.getByRole("link", { name: "Open Parley" }));
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
    });

    it("goes to New search on N, but not while typing", async () => {
        signedIn();
        restore = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
        }).restore;
        render(<App />);
        const box = await screen.findByLabelText("Message Parley");
        fireEvent.keyDown(box, { key: "n" });
        expect(window.location.pathname).toBe("/");
        fireEvent.keyDown(window, { key: "n" });
        expect(await screen.findByRole("heading", { name: "New search" })).toBeTruthy();
    });

    it("collapses the sidebar and remembers it", async () => {
        signedIn();
        restore = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
        }).restore;
        render(<App />);
        fireEvent.click(await screen.findByRole("button", { name: "Collapse sidebar" }));
        expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeTruthy();
        expect(localStorage.getItem("parley.sidebar.collapsed")).toBe("1");
    });

    it("signs out of the auth service and returns to sign in", async () => {
        const auth = fakeDevAuth({ signedIn: true });
        undo = auth.restore;
        restore = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
        }).restore;
        render(<App />);
        fireEvent.click(must((await screen.findAllByRole("link", { name: /Settings/ }))[0]));
        // Settings has its own Sign out, besides the one by the recruiter's name in the sidebar.
        await screen.findByRole("heading", { name: "Settings" });
        fireEvent.click(
            within(must(document.querySelector("main"))).getByRole("button", { name: "Sign out" }),
        );
        expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
        expect(auth.log.calls.map((c) => c.method)).toEqual(["signOut"]);
        expect(auth.log.signedIn).toBe(false);
    });

    it("sends the recruiter back to sign in when the API stops accepting the session", async () => {
        signedIn();
        let accepted = true;
        restore = fakeApi({
            "GET /api/me": () => (accepted ? { body: AVERY } : SIGNED_OUT),
            "GET /api/searches": { body: [] },
            "GET /api/settings": () => (accepted ? { body: AVERY.rules } : SIGNED_OUT),
        }).restore;
        render(<App />);
        expect(
            await screen.findByRole("heading", { name: "What should we work on, Avery?" }),
        ).toBeTruthy();
        accepted = false;
        fireEvent.click(must(screen.getAllByRole("link", { name: /Settings/ })[0]));
        expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
        expect(window.location.pathname + window.location.search).toBe("/signin?next=%2Fsettings");
    });
});
