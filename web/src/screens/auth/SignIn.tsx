/* /signin: email and password, a code instead, or Google, through the API's sign-in routes.
   Local builds with the dev adapter show the same screens on top of the dev issuer, with the
   demo accounts behind a shortcut. */

import { getAuth } from "@/lib/auth";

import { DemoAccounts } from "./DevAuth";
import { PasswordAuth } from "./PasswordAuth";
import { usePasswordClient } from "./passwordClient";

export function SignIn() {
  const auth = getAuth();
  const { client, local } = usePasswordClient();
  return (
    <>
      <PasswordAuth mode="signin" auth={client} local={local} />
      {auth.kind === "dev" ? <DemoAccounts auth={auth} /> : null}
    </>
  );
}
