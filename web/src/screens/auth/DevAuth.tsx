/* Sign-in with the dev adapter (VITE_AUTH_PROVIDER=dev). The API's dev issuer mints a token for
   any address, so this page offers the demo accounts from `make seed` and a form for any other
   address, which the API provisions as a new recruiter on the first request. Playwright drives
   this page; it never ships to production, where the API refuses to run the dev issuer. */

import { useEffect, useState, type FormEvent } from "react";

import { AuthFailure, type DemoAccount, type DevAuthClient } from "@/lib/auth";
import { checkEmail, checkName, collect, type FieldErrors } from "@/lib/validate";
import { Avatar } from "@/ui/Avatar";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";
import { Link } from "@/ui/Link";

import { AuthLayout, linkClass } from "./AuthLayout";
import { useFinishSignIn } from "./finish";

type Fields = "name" | "email";

function useDevSignIn(auth: DevAuthClient) {
  const finish = useFinishSignIn();
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  async function signIn(account: { email: string; name: string }) {
    setBusy(account.email);
    setProblem(null);
    try {
      await auth.signInAs(account);
    } catch (error) {
      setProblem(error instanceof AuthFailure ? error.message : "Signing in didn't work. Try again.");
      setBusy(null);
      return;
    }
    const trouble = await finish();
    if (trouble) {
      setProblem(trouble);
      setBusy(null);
    }
  }

  return { busy, problem, signIn };
}

function AddressForm({
  submitLabel,
  busyLabel,
  busy,
  onSubmit,
}: {
  submitLabel: string;
  busyLabel: string;
  busy: boolean;
  onSubmit: (account: { email: string; name: string }) => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [errors, setErrors] = useState<FieldErrors<Fields>>({});

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = collect<Fields>({ name: checkName(name), email: checkEmail(email) });
    setErrors(found);
    if (Object.keys(found).length) return;
    onSubmit({ email: email.trim(), name: name.trim() });
  }

  return (
    <form noValidate onSubmit={submit} className="flex flex-col gap-4">
      <Field label="Name" autoComplete="name" value={name} error={errors.name} onChange={(e) => setName(e.target.value)} />
      <Field
        label="Work email"
        type="email"
        autoComplete="email"
        value={email}
        error={errors.email}
        onChange={(e) => setEmail(e.target.value)}
      />
      <Button type="submit" variant="primary" size="lg" busy={busy} className="mt-1 w-full">
        {busy ? busyLabel : submitLabel}
      </Button>
    </form>
  );
}

function DevBadge() {
  return (
    <p className="m-0 mb-5 inline-flex items-center gap-1.5 rounded-full border border-hl-line bg-hl px-2.5 py-1 text-[12px] font-medium text-hl-ink">
      Development sign-in
    </p>
  );
}

function useAccounts(auth: DevAuthClient): readonly DemoAccount[] | null {
  const [accounts, setAccounts] = useState<readonly DemoAccount[] | null>(null);
  useEffect(() => {
    let live = true;
    void auth.loadAccounts().then((list) => live && setAccounts(list));
    return () => {
      live = false;
    };
  }, [auth]);
  return accounts;
}

export function DevSignIn({ auth }: { auth: DevAuthClient }) {
  const { busy, problem, signIn } = useDevSignIn(auth);
  const accounts = useAccounts(auth);
  return (
    <AuthLayout
      title="Sign in"
      lede="Pick a demo account, or use any address to start as a new recruiter. The API's dev issuer signs you in without a code."
      footer={
        <>
          New to Parley?{" "}
          <Link to="/signup" className={linkClass}>
            Create an account
          </Link>
        </>
      }
    >
      <DevBadge />
      {problem ? (
        <div className="mb-4">
          <FormNote>{problem}</FormNote>
        </div>
      ) : null}
      <section aria-labelledby="sign-in-as">
        <h2 id="sign-in-as" className="m-0 mb-2 text-[13px] font-medium text-ink">
          Sign in as
        </h2>
        {accounts === null ? (
          <p className="m-0 rounded-xl border border-line px-3.5 py-3 text-[13px] text-faint" aria-busy="true">
            Loading the demo accounts
          </p>
        ) : null}
        <ul className="m-0 flex list-none flex-col overflow-hidden rounded-xl border border-line p-0 empty:hidden">
          {(accounts ?? []).map((account) => (
            <li key={account.email} className="border-t border-line first:border-t-0">
              <button
                type="button"
                aria-label={`Sign in as ${account.name}`}
                disabled={busy !== null}
                aria-busy={busy === account.email || undefined}
                onClick={() => void signIn(account)}
                className="flex w-full cursor-pointer items-center gap-3 border-0 bg-card px-3.5 py-3 text-left hover:bg-soft disabled:cursor-default disabled:opacity-60"
              >
                <Avatar name={account.name} seed={account.email} />
                <span className="min-w-0 flex-1">
                  <b className="block truncate text-[14px] font-medium text-ink">{account.name}</b>
                  <span className="block truncate text-[12.5px] text-mute">{account.stage}</span>
                  <span className="block truncate font-mono text-[11.5px] text-faint">{account.email}</span>
                </span>
                <span className="text-[12.5px] text-faint">{busy === account.email ? "Signing in" : ""}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <h2 className="m-0 mt-7 mb-3 text-[13px] font-medium text-ink">Another address</h2>
      <AddressForm submitLabel="Sign in" busyLabel="Signing in" busy={busy !== null} onSubmit={(a) => void signIn(a)} />
    </AuthLayout>
  );
}

export function DevSignUp({ auth }: { auth: DevAuthClient }) {
  const { busy, problem, signIn } = useDevSignIn(auth);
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
      <DevBadge />
      {problem ? (
        <div className="mb-4">
          <FormNote>{problem}</FormNote>
        </div>
      ) : null}
      <AddressForm
        submitLabel="Create account"
        busyLabel="Creating your account"
        busy={busy !== null}
        onSubmit={(a) => void signIn(a)}
      />
    </AuthLayout>
  );
}
