/* /signup: the same paths as sign-in, with the recruiter's name for the new account. */

import { getAuth } from "@/lib/auth";

import { CodeAuth } from "./CodeAuth";
import { DevSignUp } from "./DevAuth";

export function SignUp() {
  const auth = getAuth();
  return auth.kind === "dev" ? <DevSignUp auth={auth} /> : <CodeAuth mode="signup" auth={auth} />;
}
