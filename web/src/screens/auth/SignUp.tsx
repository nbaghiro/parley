/* /signup: the same paths as sign-in, with the recruiter's name for the new account. */

import { asCodeClient, getAuth } from "@/lib/auth";

import { CodeAuth } from "./CodeAuth";
import { DemoAccounts } from "./DevAuth";

export function SignUp() {
  const auth = getAuth();
  if (auth.kind !== "dev") return <CodeAuth mode="signup" auth={auth} />;
  return (
    <>
      <CodeAuth mode="signup" auth={asCodeClient(auth)} local />
      <DemoAccounts auth={auth} />
    </>
  );
}
