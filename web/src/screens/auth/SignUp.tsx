import { useState, type FormEvent } from "react";

import { signup } from "@/lib/api/endpoints";
import { describeError } from "@/lib/api/http";
import { MIN_PASSWORD_LENGTH, checkEmail, checkName, checkPassword, collect, type FieldErrors } from "@/lib/validate";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";
import { Link } from "@/ui/Link";

import { AuthLayout, linkClass } from "./AuthLayout";
import { ResendVerification } from "./ResendVerification";

type Fields = "name" | "email" | "password";

export function SignUp() {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<FieldErrors<Fields>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** The address the account was created for, and whether the verification email went out. */
  const [created, setCreated] = useState<{ email: string; sent: boolean } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = collect<Fields>({ name: checkName(name), email: checkEmail(email), password: checkPassword(password) });
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    setProblem(null);
    try {
      const result = await signup({ name: name.trim(), email: email.trim(), password });
      setCreated({ email: result.email, sent: result.email_sent });
    } catch (error) {
      setProblem(describeError(error, "Your account couldn't be created. Try again."));
    } finally {
      setBusy(false);
    }
  }

  if (created) {
    const address = <b className="font-medium text-ink">{created.email}</b>;
    return (
      <AuthLayout
        title={created.sent ? "Check your email" : "We couldn't send the email"}
        lede={
          created.sent ? (
            <p className="m-0">
              We sent a link to {address}. Open it to confirm your address and you'll be signed in. If it hasn't
              arrived after a few minutes, check your spam folder or send it again.
            </p>
          ) : (
            <p className="m-0">
              Your account is ready, but the confirmation email to {address} didn't go out. Please send it again.
            </p>
          )
        }
        footer={
          <>
            Wrong address?{" "}
            <button type="button" className={`${linkClass} cursor-pointer border-0 bg-transparent p-0`} onClick={() => setCreated(null)}>
              Go back and change it
            </button>
          </>
        }
      >
        <div className="flex flex-col gap-5">
          <ResendVerification email={created.email} variant={created.sent ? "default" : "primary"} />
          <Link to={`/signin?email=${encodeURIComponent(created.email)}`} className={linkClass + " self-start text-[13.5px]"}>
            Go to sign in
          </Link>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Create your account"
      lede="Parley runs sourcing and outreach for one recruiter, from a single conversation."
      footer={
        <>
          Already have an account?{" "}
          <Link to="/signin" className={linkClass}>
            Sign in
          </Link>
        </>
      }
    >
      <form noValidate onSubmit={submit} className="flex flex-col gap-4">
        {problem ? <FormNote>{problem}</FormNote> : null}
        <Field
          label="Name"
          autoComplete="name"
          autoFocus
          value={name}
          error={errors.name}
          onChange={(e) => setName(e.target.value)}
        />
        <Field
          label="Work email"
          type="email"
          autoComplete="email"
          value={email}
          error={errors.email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Field
          label="Password"
          type="password"
          autoComplete="new-password"
          value={password}
          error={errors.password}
          hint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
          onChange={(e) => setPassword(e.target.value)}
        />
        <Button type="submit" variant="primary" size="lg" busy={busy} className="mt-1 w-full">
          {busy ? "Creating your account" : "Create account"}
        </Button>
      </form>
    </AuthLayout>
  );
}
