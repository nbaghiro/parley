/* Password reset. Without a token it asks for the email and mails a link; with ?token= it sets
   the new password. The API answers the same whether or not the address has an account. */

import { useState, type FormEvent } from "react";

import { requestReset, resetPassword } from "@/lib/api/endpoints";
import { describeError } from "@/lib/api/http";
import { navigate, useLocation } from "@/lib/router";
import { useSession } from "@/lib/session";
import {
  MIN_PASSWORD_LENGTH,
  checkConfirm,
  checkEmail,
  checkPassword,
  collect,
  type FieldErrors,
} from "@/lib/validate";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";
import { Link } from "@/ui/Link";

import { AuthLayout, linkClass } from "./AuthLayout";

export function Reset() {
  const { search } = useLocation();
  const token = search.get("token");
  return token ? <ChoosePassword token={token} /> : <AskForLink />;
}

function AskForLink() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | undefined>();
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = checkEmail(email);
    setError(found);
    if (found) return;
    setBusy(true);
    setProblem(null);
    try {
      await requestReset(email.trim());
      setSentTo(email.trim());
    } catch (err) {
      setProblem(describeError(err, "The reset link couldn't be sent. Try again."));
    } finally {
      setBusy(false);
    }
  }

  if (sentTo) {
    return (
      <AuthLayout
        title="Check your email"
        lede={
          <p className="m-0">
            If <b className="font-medium text-ink">{sentTo}</b> has a Parley account, we sent it a link to choose a new
            password.
          </p>
        }
        footer={
          <Link to="/signin" className={linkClass}>
            Back to sign in
          </Link>
        }
      >
        {null}
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Reset your password"
      lede="Enter the email you sign in with, and we'll send you a link to choose a new password."
      footer={
        <Link to="/signin" className={linkClass}>
          Back to sign in
        </Link>
      }
    >
      <form noValidate onSubmit={submit} className="flex flex-col gap-4">
        {problem ? <FormNote>{problem}</FormNote> : null}
        <Field
          label="Email"
          type="email"
          autoComplete="email"
          autoFocus
          value={email}
          error={error}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Button type="submit" variant="primary" size="lg" busy={busy} className="mt-1 w-full">
          {busy ? "Sending" : "Send the link"}
        </Button>
      </form>
    </AuthLayout>
  );
}

type Fields = "password" | "confirm";

function ChoosePassword({ token }: { token: string }) {
  const { refresh } = useSession();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<FieldErrors<Fields>>({});
  const [problem, setProblem] = useState<{ text: string; expired: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = collect<Fields>({ password: checkPassword(password), confirm: checkConfirm(password, confirm) });
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    setProblem(null);
    try {
      await resetPassword(token, password);
      const me = await refresh();
      if (me) navigate("/", { replace: true });
      else setDone(true);
    } catch (err) {
      const text = describeError(err, "Your password couldn't be changed. Try again.");
      setProblem({ text, expired: text.startsWith("This link has expired") });
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <AuthLayout title="Your password is changed" lede="Every other session was signed out. Sign in with the new password.">
        <Link
          to="/signin"
          className="inline-flex items-center justify-center rounded-[10px] border border-pri bg-pri px-[18px] py-[11px] text-[15px] font-medium text-pri-ink no-underline hover:opacity-[.88]"
        >
          Sign in
        </Link>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Choose a new password" lede="Changing it signs you out everywhere else.">
      <form noValidate onSubmit={submit} className="flex flex-col gap-4">
        {problem ? (
          <FormNote>
            {problem.text}{" "}
            {problem.expired ? (
              <Link to="/reset" className="font-medium text-bad underline underline-offset-2">
                Ask for a new link
              </Link>
            ) : null}
          </FormNote>
        ) : null}
        <Field
          label="New password"
          type="password"
          autoComplete="new-password"
          autoFocus
          value={password}
          error={errors.password}
          hint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
          onChange={(e) => setPassword(e.target.value)}
        />
        <Field
          label="Type it again"
          type="password"
          autoComplete="new-password"
          value={confirm}
          error={errors.confirm}
          onChange={(e) => setConfirm(e.target.value)}
        />
        <Button type="submit" variant="primary" size="lg" busy={busy} className="mt-1 w-full">
          {busy ? "Saving" : "Change password"}
        </Button>
      </form>
    </AuthLayout>
  );
}
