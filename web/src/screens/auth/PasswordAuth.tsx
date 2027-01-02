/* Signing in (/signin), signing up (/signup) and resetting a password (/reset-password), through
   the API's sign-in routes (.docs/neon-auth-plan.md, section 4). Local builds with the dev
   adapter show the same screens on top of the dev issuer, with the demo accounts behind a
   shortcut on sign-in and sign-up. Settings links to the reset page to change the password, so
   it stays open to a recruiter who is signed in, and leads back to Settings. The three pages
   share one layout and two steps:

   - the form: email and password for sign-in, with Google, "Email me a code instead" and
     "Forgot password?"; name, email and a new password for sign-up; the email alone for a reset.
   - the code step, once a six-digit code has been emailed. What the code does depends on how the
     step was reached: it confirms the address (after sign-up, or a sign-in to an address that
     was never confirmed), signs in (the code instead of a password), or, with a new password,
     resets it.

   The autocomplete attributes (email, current-password, new-password, one-time-code) are what
   password managers and the OS's code autofill look for, so they're part of the design. A
   refusal shows the API's reason (lib/auth/neon.ts), never whether an address has an account. */

import { useEffect, useMemo, useRef, useState, type ReactNode, type SubmitEvent } from "react";

import { getAuth } from "@/lib/auth/client";
import { asPasswordClient } from "@/lib/auth/dev";
import { describeAuthError } from "@/lib/auth/neon";
import type { NeonAuthClient } from "@/lib/auth/types";
import { PLAN } from "@/lib/site";
import { navigate, useLocation } from "@/lib/router";
import { useSession } from "@/lib/session";
import { clearSession, readSession, writeSession } from "@/lib/storage";
import {
    CODE_LENGTH,
    PASSWORD_MIN,
    checkCode,
    checkEmail,
    checkName,
    checkNewPassword,
    checkPassword,
    cleanCode,
    collect,
    cooldownLeft,
    type FieldErrors,
} from "@/lib/validate";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";
import { Link } from "@/ui/Link";

import { AuthLayout, linkClass } from "./AuthLayout";
import { DemoAccounts } from "./DevAuth";
import { useFinishSignIn } from "./finish";
import { GoogleButton, OrDivider } from "./GoogleButton";

/** What sign-in shows when sign-up found the address already has an account. */
const ACCOUNT_EXISTS =
    "There's already an account for this address. Sign in with its password, or use Forgot password to set a new one.";

type Mode = "signin" | "signup" | "reset";
/** What the code on the code step is for. */
type Purpose = "verify" | "sign-in" | "reset";
type Fields = "name" | "email" | "password" | "code" | "newPassword";

/** Where Google's return leg can send the browser back with ?error= (api/app/routes/auth.py). */
const RETURN_ERRORS: Record<string, string> = {
    google_cancelled: "Google sign-in was cancelled. Try again, or sign in with your email.",
    google_failed: "Google sign-in didn't finish. Try again, or sign in with your email.",
    auth_unavailable: "Sign-in is unavailable right now. Try again in a minute.",
    rate_limited: "Too many attempts. Wait a few minutes, then try again.",
};

/** The code step, kept for this tab so a reload comes back to it with the address and the resend
    countdown. The password is never kept: a confirmation code that needs it to be sent again
    asks for it on the code step (`resend`). Cleared once the session opens, on "Use a different email", and
    ignored once the code has expired. */
interface KeptStep {
    purpose: Purpose;
    email: string;
    name: string;
    sentAt: number;
}

const PURPOSES: readonly string[] = ["verify", "sign-in", "reset"];
// Past this the code has expired, so a later visit in the same tab starts from the form.
const KEPT_FOR_MS = 15 * 60 * 1000;

function keptKey(mode: Mode): string {
    return `parley.auth.code.${mode}`;
}

function isPurpose(value: unknown): value is Purpose {
    return typeof value === "string" && PURPOSES.includes(value);
}

function parseKept(value: unknown): KeptStep | null {
    if (
        typeof value !== "object" ||
        value === null ||
        !("purpose" in value && "email" in value && "name" in value && "sentAt" in value)
    )
        return null;
    const { purpose, email, name, sentAt } = value;
    if (
        !isPurpose(purpose) ||
        typeof email !== "string" ||
        !email ||
        typeof name !== "string" ||
        typeof sentAt !== "number" ||
        Date.now() - sentAt > KEPT_FOR_MS
    )
        return null;
    return { purpose, email, name, sentAt };
}

/** When the last code went out, and a clock that ticks every second until another can be
    sent, so the countdown stays current. */
function useCooldown(initial: number | null) {
    const [sentAt, setSentAt] = useState<number | null>(initial);
    const [now, setNow] = useState(() => (initial === null ? 0 : Date.now()));
    const wait = cooldownLeft(sentAt, now);
    useEffect(() => {
        if (wait <= 0) return;
        const timer = window.setInterval(() => {
            setNow(Date.now());
        }, 1000);
        return () => {
            window.clearInterval(timer);
        };
    }, [wait]);
    /** Starts the countdown, and answers when the code went out. */
    const markSent = () => {
        const at = Date.now();
        setSentAt(at);
        setNow(at);
        return at;
    };
    return { wait, markSent };
}

function LocalNote({ children }: { children: ReactNode }) {
    return (
        <span className="mt-2 block rounded-lg border border-hl-line bg-hl px-2.5 py-1.5 text-[12.5px] text-hl-ink">
            {children}
        </span>
    );
}

const plainButton = `${linkClass} cursor-pointer border-0 bg-transparent p-0`;

/** A sign-in page's address, keeping the page the recruiter was heading to. */
function authPath(path: string, params: Record<string, string>, next: string | null): string {
    const query = new URLSearchParams(params);
    if (next) query.set("next", next);
    const text = query.toString();
    return text ? `${path}?${text}` : path;
}

/** The page for `mode`. Its client is built once per page, since the local one remembers the
    name from sign-up until the code arrives. */
export function PasswordAuth({ mode }: { mode: Mode }) {
    const auth = getAuth();
    const { client, local } = useMemo(
        () =>
            auth.kind === "dev"
                ? { client: asPasswordClient(auth), local: true }
                : { client: auth, local: false },
        [auth],
    );
    return (
        <>
            <PasswordForm mode={mode} auth={client} local={local} />
            {auth.kind === "dev" && mode !== "reset" ? <DemoAccounts auth={auth} /> : null}
        </>
    );
}

function PasswordForm({ mode, auth, local }: { mode: Mode; auth: NeonAuthClient; local: boolean }) {
    const { search } = useLocation();
    const next = search.get("next");
    const authed = useSession().status === "authed";
    const finish = useFinishSignIn();
    const [kept] = useState(() => readSession(keptKey(mode), parseKept));
    const [step, setStep] = useState<"form" | "code">(kept ? "code" : "form");
    const [purpose, setPurpose] = useState<Purpose>(
        kept?.purpose ?? (mode === "reset" ? "reset" : "verify"),
    );
    const [name, setName] = useState(kept?.name ?? "");
    const [email, setEmail] = useState(kept?.email ?? search.get("email") ?? "");
    const [password, setPassword] = useState("");
    const [code, setCode] = useState("");
    const [newPassword, setNewPassword] = useState("");
    const [errors, setErrors] = useState<FieldErrors<Fields>>({});
    const [problem, setProblem] = useState<string | null>(() =>
        mode === "signin" ? (RETURN_ERRORS[search.get("error") ?? ""] ?? null) : null,
    );
    const [notice, setNotice] = useState<string | null>(() =>
        mode === "signin" && search.get("account") === "exists" ? ACCOUNT_EXISTS : null,
    );
    const [busy, setBusy] = useState<"submit" | "code" | "resend" | null>(null);
    // Back on the code step after a reload, a confirmation code needs the password to be sent
    // again, so Send a new code asks for it in place.
    const [askPassword, setAskPassword] = useState(false);
    const { wait, markSent } = useCooldown(kept?.sentAt ?? null);
    const codeRef = useRef<HTMLInputElement>(null);
    // The API has opened the session but couldn't load the recruiter (it was down, or couldn't
    // check the session). A code is used up by then, so trying again skips straight to loading.
    const signedIn = useRef(false);

    const address = email.trim();

    function begin(which: "submit" | "code" | "resend") {
        setBusy(which);
        setProblem(null);
        setNotice(null);
    }

    /** The session is open: load the recruiter and go on, or say why not. */
    async function enter() {
        signedIn.current = true;
        clearSession(keptKey(mode));
        const trouble = await finish();
        if (trouble) {
            setProblem(trouble);
            setBusy(null);
        }
    }

    function toCode(kind: Purpose) {
        const sentAt = markSent();
        writeSession(keptKey(mode), {
            purpose: kind,
            email: address,
            name: name.trim(),
            sentAt,
        } satisfies KeptStep);
        setPurpose(kind);
        setCode("");
        setErrors({});
        setStep("code");
    }

    async function attempt(
        which: "submit" | "code" | "resend",
        run: () => Promise<void>,
        fallback: string,
    ) {
        begin(which);
        try {
            await run();
        } catch (error) {
            setProblem(describeAuthError(error, fallback));
            setBusy(null);
        }
    }

    async function submitForm(event: SubmitEvent<HTMLFormElement>) {
        event.preventDefault();
        if (signedIn.current) {
            begin("submit");
            await enter();
            return;
        }
        const found = collect<Fields>({
            name: mode === "signup" ? checkName(name) : undefined,
            email: checkEmail(email),
            password:
                mode === "signin"
                    ? checkPassword(password)
                    : mode === "signup"
                      ? checkNewPassword(password)
                      : undefined,
            code: undefined,
            newPassword: undefined,
        });
        setErrors(found);
        if (Object.keys(found).length) return;

        if (mode === "signup") {
            await attempt(
                "submit",
                async () => {
                    const outcome = await auth.signUp({
                        name: name.trim(),
                        email: address,
                        password,
                    });
                    if (outcome === "sign-in") {
                        navigate(authPath("/signin", { email: address, account: "exists" }, next));
                        return;
                    }
                    toCode("verify");
                    setBusy(null);
                },
                "Your account couldn't be created. Try again.",
            );
            return;
        }
        if (mode === "reset") {
            await attempt(
                "submit",
                async () => {
                    await auth.requestReset(address);
                    toCode("reset");
                    setBusy(null);
                },
                "The code couldn't be sent. Try again.",
            );
            return;
        }
        await attempt(
            "submit",
            async () => {
                const outcome = await auth.signIn({ email: address, password });
                if (outcome === "verify") {
                    toCode("verify");
                    setBusy(null);
                    return;
                }
                await enter();
            },
            "Signing in didn't work. Try again.",
        );
    }

    /** "Email me a code instead": only the address is needed. */
    async function codeInstead() {
        const found = collect<Fields>({
            name: undefined,
            email: checkEmail(email),
            password: undefined,
            code: undefined,
            newPassword: undefined,
        });
        setErrors(found);
        if (Object.keys(found).length) return;
        await attempt(
            "code",
            async () => {
                await auth.sendCode(address);
                toCode("sign-in");
                setBusy(null);
            },
            "The code couldn't be sent. Try again.",
        );
    }

    async function submitCode(event: SubmitEvent<HTMLFormElement>) {
        event.preventDefault();
        if (signedIn.current) {
            begin("submit");
            await enter();
            return;
        }
        const found = collect<Fields>({
            name: undefined,
            email: undefined,
            password: undefined,
            code: checkCode(code),
            newPassword: purpose === "reset" ? checkNewPassword(newPassword) : undefined,
        });
        setErrors(found);
        if (Object.keys(found).length) return;
        const input = { email: address, code: cleanCode(code) };
        await attempt(
            "submit",
            async () => {
                if (purpose === "verify") await auth.verifyEmail(input);
                else if (purpose === "sign-in") await auth.signInWithCode(input);
                else {
                    const outcome = await auth.resetPassword({ ...input, password: newPassword });
                    if (outcome === "verify") {
                        // The password is set, but the address was never confirmed, so a confirmation
                        // code went out instead of a session.
                        setPassword(newPassword);
                        setNewPassword("");
                        toCode("verify");
                        setNotice(
                            "Your new password is set. Enter the code we just sent to confirm your address.",
                        );
                        setBusy(null);
                        return;
                    }
                }
                await enter();
            },
            "Signing in didn't work. Try again.",
        );
    }

    async function resend() {
        if (purpose === "verify" && !password && !askPassword) {
            // Back after a reload: sending the confirmation code again takes the password, which
            // isn't kept, so the code step asks for it, on whichever page this is.
            setAskPassword(true);
            setNotice("Enter your password and we'll send a new code.");
            return;
        }
        if (askPassword) {
            const missing = checkPassword(password);
            setErrors(missing ? { password: missing } : {});
            if (missing) return;
        }
        await attempt(
            "resend",
            async () => {
                if (purpose === "sign-in") await auth.sendCode(address);
                else if (purpose === "reset") await auth.requestReset(address);
                // A confirmation code is sent again by signing in with the password, which answers
                // `verify` and emails a fresh one while the address is unconfirmed.
                else if ((await auth.signIn({ email: address, password })) === "signed-in") {
                    await enter();
                    return;
                }
                toCode(purpose);
                setAskPassword(false);
                setNotice(`A new code is on its way to ${address}.`);
                setBusy(null);
                codeRef.current?.focus();
            },
            "The code couldn't be sent. Try again.",
        );
    }

    function changeAddress() {
        signedIn.current = false;
        setAskPassword(false);
        clearSession(keptKey(mode));
        setStep("form");
        setProblem(null);
        setNotice(null);
        setErrors({});
    }

    if (step === "code") {
        const shown = <b className="font-medium text-ink">{address}</b>;
        const action =
            purpose === "reset"
                ? "choose a new password"
                : purpose === "sign-in"
                  ? "sign in"
                  : mode === "signup"
                    ? "create your account"
                    : "confirm your address and sign in";
        const [label, working] =
            purpose === "reset"
                ? [
                      authed ? "Set new password" : "Set password and sign in",
                      "Setting your password",
                  ]
                : mode === "signup"
                  ? ["Create account", "Creating your account"]
                  : ["Sign in", "Signing in"];
        return (
            <AuthLayout
                title="Check your email"
                lede={
                    <p className="m-0">
                        {purpose === "verify" && mode === "signin"
                            ? "This address hasn't been confirmed yet. "
                            : null}
                        We sent a {CODE_LENGTH}-digit code to {shown}. Enter it below to {action}.
                        It expires in a few minutes.
                        {local ? (
                            <LocalNote>
                                Local build: no email is sent. Any six digits sign you in.
                            </LocalNote>
                        ) : null}
                    </p>
                }
                footer={
                    <>
                        Wrong address?{" "}
                        <button type="button" className={plainButton} onClick={changeAddress}>
                            Use a different email
                        </button>
                        {mode === "reset" && authed ? (
                            <>
                                {" · "}
                                <Link to="/settings" className={linkClass}>
                                    Back to Settings
                                </Link>
                            </>
                        ) : null}
                    </>
                }
            >
                <form
                    noValidate
                    onSubmit={(e) => {
                        submitCode(e).catch(() => undefined);
                    }}
                    className="flex flex-col gap-4"
                >
                    {problem ? <FormNote>{problem}</FormNote> : null}
                    {notice ? <FormNote tone="good">{notice}</FormNote> : null}
                    {/* The address, for a password manager saving the new password against it. */}
                    {purpose === "reset" ? (
                        <input
                            type="email"
                            name="email"
                            autoComplete="username"
                            value={address}
                            readOnly
                            hidden
                        />
                    ) : null}
                    <Field
                        ref={codeRef}
                        label="Code"
                        name="code"
                        inputMode="numeric"
                        autoComplete="one-time-code"
                        autoFocus
                        maxLength={CODE_LENGTH + 4}
                        value={code}
                        error={errors.code}
                        onChange={(e) => {
                            setCode(e.target.value);
                        }}
                        className="[&_input]:font-mono [&_input]:text-[18px] [&_input]:tracking-[0.3em]"
                    />
                    {purpose === "reset" ? (
                        <Field
                            label="New password"
                            name="new-password"
                            type="password"
                            autoComplete="new-password"
                            value={newPassword}
                            error={errors.newPassword}
                            hint={`At least ${String(PASSWORD_MIN)} characters.`}
                            onChange={(e) => {
                                setNewPassword(e.target.value);
                            }}
                        />
                    ) : null}
                    <Button
                        type="submit"
                        variant="primary"
                        size="lg"
                        busy={busy === "submit"}
                        className="mt-1 w-full"
                    >
                        {busy === "submit" ? working : label}
                    </Button>
                </form>
                <form
                    noValidate
                    onSubmit={(e) => {
                        e.preventDefault();
                        resend().catch(() => undefined);
                    }}
                    className="mt-4 flex flex-col gap-3"
                >
                    {askPassword ? (
                        <Field
                            label="Password"
                            name="password"
                            type="password"
                            autoComplete="current-password"
                            autoFocus
                            value={password}
                            error={errors.password}
                            hint="A new confirmation code needs your password."
                            onChange={(e) => {
                                setPassword(e.target.value);
                            }}
                        />
                    ) : null}
                    <div className="flex items-center gap-2 text-[13px] text-mute">
                        <span>Didn't get it?</span>
                        <Button
                            type="submit"
                            variant="ghost"
                            size="sm"
                            busy={busy === "resend"}
                            disabled={wait > 0}
                        >
                            {wait > 0 ? `Send a new code in ${String(wait)}s` : "Send a new code"}
                        </Button>
                    </div>
                </form>
            </AuthLayout>
        );
    }

    const footer: ReactNode =
        mode === "signup" ? (
            <>
                Already have an account?{" "}
                <Link to={authPath("/signin", {}, next)} className={linkClass}>
                    Sign in
                </Link>
            </>
        ) : mode === "reset" && authed ? (
            <Link to="/settings" className={linkClass}>
                Back to Settings
            </Link>
        ) : mode === "reset" ? (
            <>
                Remembered it?{" "}
                <Link
                    to={authPath("/signin", address ? { email: address } : {}, next)}
                    className={linkClass}
                >
                    Back to sign in
                </Link>
            </>
        ) : (
            <>
                New to Parley?{" "}
                <Link to={authPath("/signup", {}, next)} className={linkClass}>
                    Create an account
                </Link>
            </>
        );

    const title =
        mode === "signup"
            ? "Create your account"
            : mode === "reset"
              ? authed
                  ? "Change your password"
                  : "Reset your password"
              : "Sign in";
    const lede =
        mode === "signup"
            ? `Start your ${String(PLAN.trialDays)}-day trial with Google or your work email.`
            : mode === "reset"
              ? authed
                  ? "We'll send a code to your email, then you can choose a new password."
                  : "Enter the email you sign in with. We'll send you a code, then you can choose a new password."
              : "Welcome back. Continue with Google, or sign in with your email and password.";

    return (
        <AuthLayout title={title} lede={lede} footer={footer}>
            {problem || notice ? (
                <div className="mb-4 flex flex-col gap-2">
                    {problem ? <FormNote>{problem}</FormNote> : null}
                    {notice ? <FormNote tone="neutral">{notice}</FormNote> : null}
                </div>
            ) : null}
            {mode === "reset" ? null : (
                <>
                    <GoogleButton auth={auth} onProblem={setProblem} />
                    <OrDivider />
                </>
            )}
            <form
                noValidate
                onSubmit={(e) => {
                    submitForm(e).catch(() => undefined);
                }}
                className="flex flex-col gap-4"
            >
                {mode === "signup" ? (
                    <Field
                        label="Name"
                        name="name"
                        autoComplete="name"
                        value={name}
                        error={errors.name}
                        onChange={(e) => {
                            setName(e.target.value);
                        }}
                    />
                ) : null}
                <Field
                    label={mode === "signup" ? "Work email" : "Email"}
                    name="email"
                    type="email"
                    autoComplete={mode === "reset" ? "username" : "email"}
                    value={email}
                    error={errors.email}
                    hint={mode === "signup" ? "We'll email a code to confirm it." : undefined}
                    onChange={(e) => {
                        setEmail(e.target.value);
                    }}
                />
                {mode === "reset" ? null : (
                    <Field
                        label="Password"
                        name="password"
                        type="password"
                        autoComplete={mode === "signup" ? "new-password" : "current-password"}
                        value={password}
                        error={errors.password}
                        hint={
                            mode === "signup"
                                ? `At least ${String(PASSWORD_MIN)} characters.`
                                : undefined
                        }
                        aside={
                            mode === "signin" ? (
                                <Link
                                    to={authPath(
                                        "/reset-password",
                                        address ? { email: address } : {},
                                        next,
                                    )}
                                    className="text-[12.5px] text-mute underline decoration-line2 underline-offset-2 hover:text-ink"
                                >
                                    Forgot password?
                                </Link>
                            ) : undefined
                        }
                        onChange={(e) => {
                            setPassword(e.target.value);
                        }}
                    />
                )}
                <Button
                    type="submit"
                    variant="primary"
                    size="lg"
                    busy={busy === "submit"}
                    className="mt-1 w-full"
                >
                    {mode === "signup"
                        ? busy === "submit"
                            ? "Sending the code"
                            : "Continue"
                        : mode === "reset"
                          ? busy === "submit"
                              ? "Sending the code"
                              : "Email me a code"
                          : busy === "submit"
                            ? "Signing in"
                            : "Sign in"}
                </Button>
                {mode === "signin" ? (
                    <Button
                        variant="ghost"
                        size="lg"
                        busy={busy === "code"}
                        className="w-full"
                        onClick={() => {
                            codeInstead().catch(() => undefined);
                        }}
                    >
                        {busy === "code" ? "Sending the code" : "Email me a code instead"}
                    </Button>
                ) : null}
                {mode === "signup" ? (
                    <p className="m-0 text-center text-[12.5px] leading-[1.5] text-faint">
                        By creating an account you agree to the{" "}
                        <Link
                            to="/terms"
                            className="text-mute underline decoration-line2 underline-offset-2 hover:text-ink"
                        >
                            Terms of Service
                        </Link>{" "}
                        and{" "}
                        <Link
                            to="/privacy"
                            className="text-mute underline decoration-line2 underline-offset-2 hover:text-ink"
                        >
                            Privacy Policy
                        </Link>
                        .
                    </p>
                ) : null}
            </form>
        </AuthLayout>
    );
}
