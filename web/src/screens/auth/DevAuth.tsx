/* The demo accounts, for local builds only (VITE_AUTH_PROVIDER=dev). Sign-in and sign-up show the
   production screens; this dialog sits behind them and opens with Option+Shift+D, by typing
   "demo" anywhere outside a field, or with ?demo in the address (which the tests use). It lists
   the accounts from `make seed` and takes any other address, which the API's dev issuer signs in
   without a code. It never ships to production, where the API refuses to run the dev issuer. */

import { useCallback, useEffect, useState, type SubmitEvent } from "react";
import { Dialog } from "radix-ui";

import { AuthFailure, type DemoAccount, type DevAuthClient } from "@/lib/auth/types";
import { useLocation } from "@/lib/router";
import { checkEmail, checkName, collect, type FieldErrors } from "@/lib/validate";
import { Avatar } from "@/ui/Avatar";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";
import { Icon } from "@/ui/Icon";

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
            setProblem(
                error instanceof AuthFailure ? error.message : "Signing in didn't work. Try again.",
            );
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

type Accounts =
    | { status: "loading" }
    | { status: "failed" }
    | { status: "ready"; list: readonly DemoAccount[] };

function useAccounts(auth: DevAuthClient, open: boolean): Accounts {
    const [accounts, setAccounts] = useState<Accounts>({ status: "loading" });
    const wanted = open && accounts.status !== "ready";
    useEffect(() => {
        if (!wanted) return;
        let live = true;
        auth.loadAccounts().then(
            (list) => {
                if (live) setAccounts({ status: "ready", list });
            },
            () => {
                if (live) setAccounts({ status: "failed" });
            },
        );
        return () => {
            live = false;
        };
    }, [auth, wanted]);
    return accounts;
}

/** Option+Shift+D, or "demo" typed outside a field. */
function useSecretShortcut(onTrigger: () => void) {
    useEffect(() => {
        let typed = "";
        function onKey(event: KeyboardEvent) {
            if (event.altKey && event.shiftKey && event.code === "KeyD") {
                event.preventDefault();
                onTrigger();
                return;
            }
            const target = event.target instanceof HTMLElement ? event.target : null;
            if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
            if (event.metaKey || event.ctrlKey || event.altKey || event.key.length !== 1) return;
            typed = (typed + event.key.toLowerCase()).slice(-4);
            if (typed === "demo") {
                typed = "";
                onTrigger();
            }
        }
        window.addEventListener("keydown", onKey);
        return () => {
            window.removeEventListener("keydown", onKey);
        };
    }, [onTrigger]);
}

function AddressForm({
    busy,
    onSubmit,
}: {
    busy: boolean;
    onSubmit: (account: { email: string; name: string }) => void;
}) {
    const [name, setName] = useState("");
    const [email, setEmail] = useState("");
    const [errors, setErrors] = useState<FieldErrors<Fields>>({});

    function submit(event: SubmitEvent<HTMLFormElement>) {
        event.preventDefault();
        const found = collect<Fields>({ name: checkName(name), email: checkEmail(email) });
        setErrors(found);
        if (Object.keys(found).length) return;
        onSubmit({ email: email.trim(), name: name.trim() });
    }

    return (
        <form
            noValidate
            onSubmit={submit}
            className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
        >
            <Field
                label="Name"
                autoComplete="off"
                value={name}
                error={errors.name}
                onChange={(e) => {
                    setName(e.target.value);
                }}
            />
            <Field
                label="Work email"
                type="email"
                autoComplete="off"
                value={email}
                error={errors.email}
                onChange={(e) => {
                    setEmail(e.target.value);
                }}
            />
            <Button type="submit" variant="primary" busy={busy} className="sm:mb-px">
                {busy ? "Signing in" : "Sign in"}
            </Button>
        </form>
    );
}

export function DemoAccounts({ auth }: { auth: DevAuthClient }) {
    const { search } = useLocation();
    const [open, setOpen] = useState(() => search.has("demo"));
    const accounts = useAccounts(auth, open);
    const { busy, problem, signIn } = useDevSignIn(auth);
    const openDialog = useCallback(() => {
        setOpen(true);
    }, []);
    useSecretShortcut(openDialog);

    return (
        <Dialog.Root open={open} onOpenChange={setOpen}>
            <Dialog.Portal>
                <Dialog.Overlay className="fixed inset-0 z-40 bg-[rgba(20,20,18,.32)] backdrop-blur-[2px]" />
                <Dialog.Content
                    aria-describedby={undefined}
                    data-theme="light"
                    className="fixed top-1/2 left-1/2 z-50 flex max-h-[calc(100vh-32px)] w-[min(560px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl border border-line bg-card text-ink shadow-pop outline-none"
                >
                    <header className="flex items-start gap-3 border-b border-line px-5 py-4">
                        <div className="min-w-0 flex-1">
                            <Dialog.Title className="m-0 text-[16px] font-semibold">
                                Demo accounts
                            </Dialog.Title>
                            <p className="m-0 mt-0.5 text-[13px] text-mute">
                                Local builds only. Each account is a recruiter at a different stage.
                            </p>
                        </div>
                        <span className="rounded-full border border-hl-line bg-hl px-2 py-0.5 text-[11.5px] font-medium text-hl-ink">
                            Development
                        </span>
                        <Dialog.Close
                            aria-label="Close"
                            className="grid size-7 cursor-pointer place-items-center rounded-md border-0 bg-transparent text-mute hover:bg-soft hover:text-ink"
                        >
                            <Icon name="x" size={15} />
                        </Dialog.Close>
                    </header>
                    <div className="overflow-auto px-5 py-4">
                        {problem ? (
                            <div className="mb-3">
                                <FormNote>{problem}</FormNote>
                            </div>
                        ) : null}
                        <section aria-labelledby="sign-in-as">
                            <h2
                                id="sign-in-as"
                                className="m-0 mb-2 text-[13px] font-medium text-ink"
                            >
                                Sign in as
                            </h2>
                            {accounts.status === "loading" ? (
                                <p
                                    className="m-0 rounded-xl border border-line px-3.5 py-3 text-[13px] text-faint"
                                    aria-busy="true"
                                >
                                    Loading the demo accounts
                                </p>
                            ) : accounts.status === "failed" ? (
                                <p
                                    role="alert"
                                    className="m-0 rounded-xl border border-line px-3.5 py-3 text-[13px] text-bad"
                                >
                                    The demo accounts couldn't be loaded. You can still sign in with
                                    another address below.
                                </p>
                            ) : null}
                            <ul className="m-0 grid list-none gap-1.5 p-0 empty:hidden sm:grid-cols-2">
                                {(accounts.status === "ready" ? accounts.list : []).map(
                                    (account) => (
                                        <li key={account.email}>
                                            <button
                                                type="button"
                                                aria-label={`Sign in as ${account.name}`}
                                                disabled={busy !== null}
                                                aria-busy={busy === account.email || undefined}
                                                onClick={() => {
                                                    signIn(account).catch(() => undefined);
                                                }}
                                                className="flex w-full cursor-pointer items-center gap-2.5 rounded-xl border border-line bg-card px-3 py-2.5 text-left hover:border-line2 hover:bg-soft disabled:cursor-default disabled:opacity-60"
                                            >
                                                <Avatar
                                                    name={account.name}
                                                    seed={account.email}
                                                    src={account.image}
                                                />
                                                <span className="min-w-0 flex-1">
                                                    <b className="block truncate text-[13.5px] font-medium text-ink">
                                                        {account.name}
                                                    </b>
                                                    <span className="block truncate text-[12px] text-mute">
                                                        {busy === account.email
                                                            ? "Signing in"
                                                            : account.stage}
                                                    </span>
                                                </span>
                                            </button>
                                        </li>
                                    ),
                                )}
                            </ul>
                        </section>
                        <h2 className="m-0 mt-5 mb-2 text-[13px] font-medium text-ink">
                            Another address
                        </h2>
                        <AddressForm
                            busy={busy !== null}
                            onSubmit={(a) => {
                                signIn(a).catch(() => undefined);
                            }}
                        />
                    </div>
                </Dialog.Content>
            </Dialog.Portal>
        </Dialog.Root>
    );
}
