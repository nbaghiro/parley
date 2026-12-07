/* /signup: name, work email and a password, then the code that confirms the address. */

import { getAuth } from "@/lib/auth";

import { DemoAccounts } from "./DevAuth";
import { PasswordAuth } from "./PasswordAuth";
import { usePasswordClient } from "./passwordClient";

export function SignUp() {
  const auth = getAuth();
  const { client, local } = usePasswordClient();
  return (
    <>
      <PasswordAuth mode="signup" auth={client} local={local} />
      {auth.kind === "dev" ? <DemoAccounts auth={auth} /> : null}
    </>
  );
}
