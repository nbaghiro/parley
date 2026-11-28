/* /signin: Neon Auth (Google, or email and a one-time code), or the demo-account list when the
   app runs with the dev adapter. */

import { getAuth } from "@/lib/auth";

import { CodeAuth } from "./CodeAuth";
import { DevSignIn } from "./DevAuth";

export function SignIn() {
  const auth = getAuth();
  return auth.kind === "dev" ? <DevSignIn auth={auth} /> : <CodeAuth mode="signin" auth={auth} />;
}
