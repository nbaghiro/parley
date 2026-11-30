/* /signin: Neon Auth (Google, or email and a one-time code). Local builds with the dev adapter
   show the same screens on top of the dev issuer, with the demo accounts behind a shortcut. */

import { asCodeClient, getAuth } from "@/lib/auth";

import { CodeAuth } from "./CodeAuth";
import { DemoAccounts } from "./DevAuth";

export function SignIn() {
  const auth = getAuth();
  if (auth.kind !== "dev") return <CodeAuth mode="signin" auth={auth} />;
  return (
    <>
      <CodeAuth mode="signin" auth={asCodeClient(auth)} local />
      <DemoAccounts auth={auth} />
    </>
  );
}
