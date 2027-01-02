/* Delete account, at the foot of Settings (.docs/auth.md, decision D6). DELETE
   /api/me stops every workflow, revokes Gmail, removes Parley's rows and files and the sign-in
   account at Neon Auth, and clears the session cookie (.docs/data-model.md, section 6). It can't
   be undone, so the button only works once the recruiter has typed their own address. */

import { useEffect, useRef, useState, type SubmitEvent } from "react";

import { deleteAccount } from "@/lib/api/endpoints";
import { describeError } from "@/lib/api/http";
import { useMe, useSession } from "@/lib/session";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Field, FormNote } from "@/ui/Field";

function same(a: string, b: string): boolean {
    return a.trim().toLowerCase() === b.trim().toLowerCase();
}

export function DeleteAccount() {
    const me = useMe();
    const { signOut } = useSession();
    const [open, setOpen] = useState(false);
    const [typed, setTyped] = useState("");
    const [busy, setBusy] = useState(false);
    const [problem, setProblem] = useState<string | null>(null);
    const confirmed = same(typed, me.user.email);
    const opener = useRef<HTMLButtonElement>(null);
    const refocus = useRef(false);
    useEffect(() => {
        if (refocus.current) opener.current?.focus();
        refocus.current = false;
    });

    function cancel() {
        refocus.current = true;
        setOpen(false);
        setTyped("");
        setProblem(null);
    }

    async function submit(event: SubmitEvent<HTMLFormElement>) {
        event.preventDefault();
        if (!confirmed || busy) return;
        setBusy(true);
        setProblem(null);
        try {
            await signOut("/", deleteAccount);
        } catch (error) {
            setProblem(describeError(error, "Your account couldn't be deleted. Try again."));
            setBusy(false);
        }
    }

    return (
        <Card className="mt-0">
            <div className="flex flex-col gap-3 p-4 text-[13px]">
                <p className="m-0 text-mute">
                    Deleting your account cancels any plan you have straight away, stops every
                    search and sequence, disconnects Gmail, and removes your searches, people,
                    messages and files from Parley. Emails that were already sent stay with the
                    people who received them. This can't be undone.
                </p>
                {open ? (
                    <form
                        noValidate
                        onSubmit={(e) => {
                            submit(e).catch(() => undefined);
                        }}
                        onKeyDown={(e) => {
                            if (e.key === "Escape" && !busy) {
                                e.stopPropagation();
                                cancel();
                            }
                        }}
                        className="flex flex-col gap-3"
                    >
                        {problem ? <FormNote>{problem}</FormNote> : null}
                        <Field
                            label={`Type ${me.user.email} to confirm`}
                            name="confirm-email"
                            autoComplete="off"
                            autoCapitalize="none"
                            spellCheck={false}
                            autoFocus
                            value={typed}
                            onChange={(e) => {
                                setTyped(e.target.value);
                            }}
                        />
                        <div className="flex justify-end gap-2">
                            <Button size="sm" variant="ghost" disabled={busy} onClick={cancel}>
                                Cancel
                            </Button>
                            <Button
                                type="submit"
                                size="sm"
                                busy={busy}
                                disabled={!confirmed}
                                className="text-bad"
                            >
                                {busy ? "Deleting your account" : "Delete my account"}
                            </Button>
                        </div>
                    </form>
                ) : (
                    <div className="flex justify-end">
                        <Button
                            ref={opener}
                            size="sm"
                            className="text-bad"
                            onClick={() => {
                                setOpen(true);
                            }}
                        >
                            Delete account
                        </Button>
                    </div>
                )}
            </div>
        </Card>
    );
}
