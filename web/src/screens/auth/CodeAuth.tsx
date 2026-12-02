/* Sign in and sign up through Neon Auth: Google, or an email address and a one-time code. The
   two pages differ only in the name field and the copy; Neon Auth creates the account on the
   first verified code, so "sign up" is a sign-in that also carries the recruiter's name. */

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";

import { AuthFailure, type NeonAuthClient } from "@/lib/auth";
import { PLAN } from "@/lib/site";
import { useLocation } from "@/lib/router";
import {
  CODE_LENGTH,
  checkCode,
  checkEmail,
  checkName,
  cleanCode,
  collect,
  cooldownLeft,
  type FieldErrors,
} from "@/lib/validate";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";
import { Link } from "@/ui/Link";

import { AuthLayout, linkClass } from "./AuthLayout";
import { useFinishSignIn } from "./finish";
import { GoogleButton, OrDivider } from "./GoogleButton";

type Mode = "signin" | "signup";
type Fields = "name" | "email" | "code";

function failureText(error: unknown, fallback: string): string {
  return error instanceof AuthFailure ? error.message : fallback;
}

/** When the last code went out, and a clock that ticks every second until another can be
    sent, so the countdown stays current. */
function useCooldown() {
  const [sentAt, setSentAt] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  const wait = cooldownLeft(sentAt, now);
  useEffect(() => {
    if (wait <= 0) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [wait]);
  const markSent = () => {
    const at = Date.now();
    setSentAt(at);
    setNow(at);
  };
  return { wait, markSent };
}

export function CodeAuth({ mode, auth, local = false }: { mode: Mode; auth: NeonAuthClient; local?: boolean }) {
  const { search } = useLocation();
  const finish = useFinishSignIn();
  const [step, setStep] = useState<"details" | "code">("details");
  const [name, setName] = useState("");
  const [email, setEmail] = useState(search.get("email") ?? "");
  const [code, setCode] = useState("");
  const [errors, setErrors] = useState<FieldErrors<Fields>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<"send" | "verify" | "resend" | null>(null);
  const { wait, markSent } = useCooldown();
  const codeRef = useRef<HTMLInputElement>(null);
  // Neon has accepted the code but Parley's API didn't open the account (it was down, or
  // couldn't check the token). The code is used up, so trying again skips straight to the API.
  const verified = useRef(false);

  async function sendCode(event: FormEvent) {
    event.preventDefault();
    const found = collect<Fields>({
      name: mode === "signup" ? checkName(name) : undefined,
      email: checkEmail(email),
      code: undefined,
    });
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy("send");
    setProblem(null);
    try {
      await auth.sendCode(email.trim());
      markSent();
      setCode("");
      setNotice(null);
      setStep("code");
    } catch (error) {
      setProblem(failureText(error, "The code couldn't be sent. Try again."));
    } finally {
      setBusy(null);
    }
  }

  async function resend() {
    setBusy("resend");
    setProblem(null);
    setNotice(null);
    try {
      await auth.sendCode(email.trim());
      markSent();
      setCode("");
      setNotice(`A new code is on its way to ${email.trim()}.`);
      codeRef.current?.focus();
    } catch (error) {
      setProblem(failureText(error, "The code couldn't be sent. Try again."));
    } finally {
      setBusy(null);
    }
  }

  async function verify(event: FormEvent) {
    event.preventDefault();
    if (verified.current) {
      setBusy("verify");
      setProblem(null);
      setNotice(null);
      const trouble = await finish();
      if (trouble) {
        setProblem(trouble);
        setBusy(null);
      }
      return;
    }
    const found = collect<Fields>({ name: undefined, email: undefined, code: checkCode(code) });
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy("verify");
    setProblem(null);
    setNotice(null);
    try {
      await auth.verifyCode({
        email: email.trim(),
        code: cleanCode(code),
        ...(mode === "signup" ? { name: name.trim() } : {}),
      });
    } catch (error) {
      setProblem(failureText(error, "Signing in didn't work. Try again."));
      setBusy(null);
      return;
    }
    verified.current = true;
    const trouble = await finish();
    if (trouble) {
      setProblem(trouble);
      setBusy(null);
    }
  }

  const otherPage: ReactNode =
    mode === "signin" ? (
      <>
        New to Parley?{" "}
        <Link to="/signup" className={linkClass}>
          Create an account
        </Link>
      </>
    ) : (
      <>
        Already have an account?{" "}
        <Link to="/signin" className={linkClass}>
          Sign in
        </Link>
      </>
    );

  if (step === "code") {
    const address = <b className="font-medium text-ink">{email.trim()}</b>;
    return (
      <AuthLayout
        title="Check your email"
        lede={
          <p className="m-0">
            We sent a {CODE_LENGTH}-digit code to {address}. Enter it below to{" "}
            {mode === "signup" ? "create your account" : "sign in"}. It expires in a few minutes.
            {local ? (
              <span className="mt-2 block rounded-lg border border-hl-line bg-hl px-2.5 py-1.5 text-[12.5px] text-hl-ink">
                Local build: no email is sent. Any six digits sign you in.
              </span>
            ) : null}
          </p>
        }
        footer={
          <>
            Wrong address?{" "}
            <button
              type="button"
              className={`${linkClass} cursor-pointer border-0 bg-transparent p-0`}
              onClick={() => {
                verified.current = false;
                setStep("details");
                setProblem(null);
                setNotice(null);
                setErrors({});
              }}
            >
              Use a different email
            </button>
          </>
        }
      >
        <form noValidate onSubmit={verify} className="flex flex-col gap-4">
          {problem ? <FormNote>{problem}</FormNote> : null}
          {notice ? <FormNote tone="good">{notice}</FormNote> : null}
          <Field
            ref={codeRef}
            label="Code"
            inputMode="numeric"
            autoComplete="one-time-code"
            autoFocus
            maxLength={CODE_LENGTH + 4}
            value={code}
            error={errors.code}
            onChange={(e) => setCode(e.target.value)}
            className="[&_input]:font-mono [&_input]:text-[18px] [&_input]:tracking-[0.3em]"
          />
          <Button type="submit" variant="primary" size="lg" busy={busy === "verify"} className="mt-1 w-full">
            {busy === "verify"
              ? mode === "signup"
                ? "Creating your account"
                : "Signing in"
              : mode === "signup"
                ? "Create account"
                : "Sign in"}
          </Button>
        </form>
        <div className="mt-4 flex items-center gap-2 text-[13px] text-mute">
          <span>Didn't get it?</span>
          <Button variant="ghost" size="sm" busy={busy === "resend"} disabled={wait > 0} onClick={() => {
resend().catch(() => undefined);
}}>
            {wait > 0 ? `Send a new code in ${wait}s` : "Send a new code"}
          </Button>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title={mode === "signup" ? "Create your account" : "Sign in"}
      lede={
        mode === "signup"
          ? `Start your ${PLAN.trialDays}-day trial with Google or your work email.`
          : "Welcome back. Continue with Google, or get a one-time code by email."
      }
      footer={otherPage}
    >
      {problem ? (
        <div className="mb-4">
          <FormNote>{problem}</FormNote>
        </div>
      ) : null}
      <GoogleButton auth={auth} onProblem={setProblem} />
      <OrDivider />
      <form noValidate onSubmit={sendCode} className="flex flex-col gap-4">
        {mode === "signup" ? (
          <Field
            label="Name"
            autoComplete="name"
            value={name}
            error={errors.name}
            onChange={(e) => setName(e.target.value)}
          />
        ) : null}
        <Field
          label={mode === "signup" ? "Work email" : "Email"}
          type="email"
          autoComplete="email"
          value={email}
          error={errors.email}
          hint="We'll email you a one-time code. There's no password to remember."
          onChange={(e) => setEmail(e.target.value)}
        />
        <Button type="submit" variant="primary" size="lg" busy={busy === "send"} className="mt-1 w-full">
          {busy === "send" ? "Sending the code" : "Email me a code"}
        </Button>
        {mode === "signup" ? (
          <p className="m-0 text-center text-[12.5px] leading-[1.5] text-faint">
            By creating an account you agree to the{" "}
            <Link to="/terms" className="text-mute underline decoration-line2 underline-offset-2 hover:text-ink">
              Terms of Service
            </Link>{" "}
            and{" "}
            <Link to="/privacy" className="text-mute underline decoration-line2 underline-offset-2 hover:text-ink">
              Privacy Policy
            </Link>
            .
          </p>
        ) : null}
      </form>
    </AuthLayout>
  );
}
