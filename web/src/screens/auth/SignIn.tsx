import { useState, type FormEvent } from "react";

import { login } from "@/lib/api/endpoints";
import { describeError, errorCode } from "@/lib/api/http";
import { navigate, safeNext, useLocation } from "@/lib/router";
import { useSession } from "@/lib/session";
import { checkEmail, collect, type FieldErrors } from "@/lib/validate";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";
import { Link } from "@/ui/Link";

import { AuthLayout, linkClass } from "./AuthLayout";
import { ResendVerification } from "./ResendVerification";

type Fields = "email" | "password";

export function SignIn() {
  const { search } = useLocation();
  const { refresh } = useSession();
  const [email, setEmail] = useState(search.get("email") ?? "");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<FieldErrors<Fields>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** Set when the password was right but the address isn't confirmed, to offer a new link. */
  const [unconfirmed, setUnconfirmed] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = collect<Fields>({
      email: checkEmail(email),
      password: password ? undefined : "Enter your password.",
    });
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    setProblem(null);
    setUnconfirmed(null);
    try {
      await login(email.trim(), password);
      const me = await refresh();
      if (me) navigate(safeNext(search.get("next")), { replace: true });
      else setProblem("You signed in, but the session didn't stick. Check that cookies are allowed for this site.");
    } catch (error) {
      setProblem(describeError(error, "Signing in didn't work. Try again."));
      if (errorCode(error) === "email_not_verified") setUnconfirmed(email.trim());
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout
      title="Sign in"
      footer={
        <>
          New to Parley?{" "}
          <Link to="/signup" className={linkClass}>
            Create an account
          </Link>
        </>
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
          error={errors.email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Field
          label="Password"
          type="password"
          autoComplete="current-password"
          value={password}
          error={errors.password}
          onChange={(e) => setPassword(e.target.value)}
          aside={
            <Link to="/reset" className="text-[12.5px] text-mute no-underline hover:text-ink">
              Forgot your password?
            </Link>
          }
        />
        <Button type="submit" variant="primary" size="lg" busy={busy} className="mt-1 w-full">
          {busy ? "Signing in" : "Sign in"}
        </Button>
      </form>
      {unconfirmed ? (
        <div className="mt-5">
          <ResendVerification key={unconfirmed} email={unconfirmed} />
        </div>
      ) : null}
    </AuthLayout>
  );
}
