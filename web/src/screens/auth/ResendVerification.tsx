/* "Send the link again" for the verification email, used on sign-up, sign-in and the verify
   page. With a known address it's a single button; without one it asks for the address first.
   The API answers 202 whether or not the address has an account waiting, so the confirmation
   doesn't claim more than that. */

import { useState, type FormEvent } from "react";

import { resendVerification } from "@/lib/api/endpoints";
import { describeError } from "@/lib/api/http";
import { checkEmail } from "@/lib/validate";
import { Button } from "@/ui/Button";
import { Field, FormNote } from "@/ui/Field";

type State = { kind: "idle" } | { kind: "busy" } | { kind: "sent"; to: string } | { kind: "failed"; text: string };

export function ResendVerification({ email, variant = "default" }: { email?: string; variant?: "default" | "primary" }) {
  const [typed, setTyped] = useState("");
  const [fieldError, setFieldError] = useState<string | undefined>();
  const [state, setState] = useState<State>({ kind: "idle" });

  async function submit(event: FormEvent) {
    event.preventDefault();
    const address = (email ?? typed).trim();
    if (email === undefined) {
      const found = checkEmail(address);
      setFieldError(found);
      if (found) return;
    }
    setState({ kind: "busy" });
    try {
      await resendVerification(address);
      setState({ kind: "sent", to: address });
    } catch (error) {
      setState({ kind: "failed", text: describeError(error, "The link couldn't be sent. Please try again.") });
    }
  }

  return (
    <form noValidate onSubmit={submit} className="flex flex-col gap-3">
      {state.kind === "sent" ? (
        <FormNote tone="good">
          If {state.to} is waiting for confirmation, we sent it a new link. It can take a minute to arrive.
        </FormNote>
      ) : null}
      {state.kind === "failed" ? <FormNote>{state.text}</FormNote> : null}
      {email === undefined ? (
        <Field
          label="Email"
          type="email"
          autoComplete="email"
          value={typed}
          error={fieldError}
          onChange={(e) => setTyped(e.target.value)}
        />
      ) : null}
      <Button type="submit" variant={variant} busy={state.kind === "busy"} className="self-start">
        {state.kind === "busy" ? "Sending" : "Send the link again"}
      </Button>
    </form>
  );
}
