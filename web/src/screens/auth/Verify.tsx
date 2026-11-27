/* The page the verification email links to: /verify?token=... It asks for the password the
   account was created with before it confirms anything. Anyone can sign up any address with a
   password they pick, so the link alone only proves the person reads the inbox; needing the
   password too means someone who signed up an address they don't own can't have the owner
   confirm it for them. The API signs the recruiter in on the request that confirms the address,
   so that goes to Today. A link for an address confirmed earlier offers sign-in, and a bad or
   expired link offers a new one. Once the link is used up, the token is taken out of the address
   bar so it doesn't linger in the browser history. */

import { useState, type FormEvent } from "react";

import { verifyEmail } from "@/lib/api/endpoints";
import { describeError, errorCode } from "@/lib/api/http";
import { navigate, useLocation } from "@/lib/router";
import { useSession } from "@/lib/session";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";
import { Link } from "@/ui/Link";

import { AuthLayout, linkClass } from "./AuthLayout";
import { ResendVerification } from "./ResendVerification";

type State =
  | { kind: "asking" }
  | { kind: "verified" }
  | { kind: "already" }
  | { kind: "failed"; text: string }
  | { kind: "missing" };

const buttonLink =
  "inline-flex items-center justify-center rounded-[10px] border border-pri bg-pri px-[18px] py-[11px] text-[15px] font-medium text-pri-ink no-underline hover:opacity-[.88]";

function dropTokenFromAddress(): void {
  window.history.replaceState(window.history.state, "", window.location.pathname);
}

export function Verify() {
  const { search } = useLocation();
  const { refresh } = useSession();
  // Read once: the token is removed from the address when the link is used up.
  const [token] = useState(() => search.get("token") ?? "");
  const [state, setState] = useState<State>(token ? { kind: "asking" } : { kind: "missing" });
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | undefined>();
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = password ? undefined : "Enter your password.";
    setError(found);
    if (found) return;
    setBusy(true);
    setProblem(null);
    try {
      await verifyEmail(token, password);
      dropTokenFromAddress();
      const me = await refresh();
      if (me) navigate("/", { replace: true });
      else setState({ kind: "verified" });
    } catch (err) {
      const code = errorCode(err);
      if (code === "already_verified") {
        dropTokenFromAddress();
        setState({ kind: "already" });
      } else if (code === "link_invalid") {
        dropTokenFromAddress();
        setState({ kind: "failed", text: describeError(err, "This link has expired or was already used.") });
      } else {
        // A wrong password, a lockout or the API being down: the link still works, so stay here.
        setProblem(describeError(err, "Your email couldn't be confirmed. Try again."));
      }
    } finally {
      setBusy(false);
    }
  }

  if (state.kind === "asking") {
    return (
      <AuthLayout
        title="Confirm your email"
        lede="Enter the password you chose when you signed up. This shows the account is yours."
        footer={
          <>
            Didn't sign up for Parley? You can ignore the email, or{" "}
            <Link to="/reset" className={linkClass}>
              reset the password
            </Link>{" "}
            to use this address yourself.
          </>
        }
      >
        <form noValidate onSubmit={submit} className="flex flex-col gap-4">
          {problem ? <FormNote>{problem}</FormNote> : null}
          <Field
            label="Password"
            type="password"
            autoComplete="current-password"
            autoFocus
            value={password}
            error={error}
            onChange={(e) => setPassword(e.target.value)}
          />
          <Button type="submit" variant="primary" size="lg" busy={busy} className="mt-1 w-full">
            {busy ? "Confirming" : "Confirm email"}
          </Button>
        </form>
      </AuthLayout>
    );
  }
  if (state.kind === "verified") {
    return (
      <AuthLayout
        title="Your email is confirmed"
        lede="You couldn't be signed in automatically. Check that cookies are allowed for this site, then sign in."
      >
        <Link to="/signin" className={buttonLink}>
          Sign in
        </Link>
      </AuthLayout>
    );
  }
  if (state.kind === "already") {
    return (
      <AuthLayout title="Your email is already confirmed" lede="Sign in with your email and password to continue.">
        <Link to="/signin" className={buttonLink}>
          Sign in
        </Link>
      </AuthLayout>
    );
  }
  if (state.kind === "missing") {
    return (
      <AuthLayout
        title="This link is incomplete"
        lede="Open the link from the confirmation email again. If your email app split it across lines, copy the whole address. You can also ask for a new link below."
        footer={
          <Link to="/signin" className={linkClass}>
            Go to sign in
          </Link>
        }
      >
        <ResendVerification />
      </AuthLayout>
    );
  }
  return (
    <AuthLayout
      title="This link didn't work"
      lede={
        <p className="m-0">
          {state.text} Enter your email and we'll send a new link. If you've already confirmed your address, sign in
          instead.
        </p>
      }
      footer={
        <Link to="/signin" className={linkClass}>
          Go to sign in
        </Link>
      }
    >
      <ResendVerification variant="primary" />
    </AuthLayout>
  );
}
