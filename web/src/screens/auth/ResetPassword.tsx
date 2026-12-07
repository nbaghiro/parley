/* /reset-password: an emailed code and a new password, then signed in. Settings links here to
   change the password, so it stays open to a recruiter who is signed in. */

import { PasswordAuth } from "./PasswordAuth";
import { usePasswordClient } from "./passwordClient";

export function ResetPassword() {
  const { client, local } = usePasswordClient();
  return <PasswordAuth mode="reset" auth={client} local={local} />;
}
