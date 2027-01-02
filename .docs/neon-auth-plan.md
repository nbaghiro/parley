# Sign-in on Neon Auth, server side

Status: built, waiting for the Neon settings in section 5. Written 2026-12-07; password sign-in added the same day.

Parley already keeps identity in Neon Auth. This plan moves the conversation with Neon from the
browser to the API, the way Cellwise does it, adds sign-in with a password, and sets up the Neon
branches for a hosted deployment. It is written to be carried out by the workflow in
`.claude/workflows/neon-auth.js` once it's approved.

## 1. Where Parley is today

- **Neon project** `patient-mode-21167986`, with two branches. Both have Neon Auth on
  (Better Auth, owned by Neon):

  | Branch | Auth URL host | Trusted domains | Localhost |
  |---|---|---|---|
  | `main` | `ep-broad-sound-be9vgz2a.neonauth…` | none | allowed |
  | `dev` | `ep-lingering-pine-bewzbzg8.neonauth…` | `http://parley.localhost` | allowed |

  On both: email and password with verification by code, sign-in after verification, Google
  through Neon's shared credentials, Neon's shared email sender (`auth@mail.myneon.app`, sent
  as "Neon Auth"), and the organization plugin on (Parley doesn't use it).

- **The web app talks to Neon directly** through `@neondatabase/neon-js` `0.9.0-beta`
  (`web/src/lib/auth/neon.ts`). Sign-in is passwordless: an emailed code, or Google. The
  session lives in Neon's cookie on Neon's own domain. The app asks Neon for a JWT
  (`set-auth-jwt`) and sends it to the API as `Authorization: Bearer`.
- **The API only verifies tokens** (`api/app/auth.py`): EdDSA JWTs checked against the
  branch's JWKS, `iss` and `aud`, and the verified-email claim. The first request from a new
  Neon user creates their `user` row.
- **Tests never call Neon.** A development issuer signs tokens for the backend tests and
  Playwright. The production sign-in screens are tested twice: against a fake Neon client
  (`fake-neon` build, `web/e2e/neon/`) and with the real SDK against stubbed endpoints
  (`web/e2e/neon-sdk/`).
- **Deleting an account** (`DELETE /api/me`) removes Parley's rows, files, workflows and the
  Gmail grant, but not the Neon user, and Settings has no button for it.

## 2. Why move it to the API

1. **The session cookie is third-party.** Once the app runs on its own domain, Neon's
   cookie sits on `*.neonauth.…neon.tech`, a different site. Safari blocks third-party
   cookies by default and Firefox partitions them, so sign-in can fail to stick or sessions
   can vanish. This hasn't been tested on a deployed domain yet. Cellwise avoids it by keeping
   the session in a first-party cookie the API sets, which is the main reason for this plan.
2. **One place holds the protocol.** The browser stops depending on a beta SDK whose error
   handling `neon.ts` has to work around. The API pins the handful of Better Auth endpoints it
   calls, and tests them in one module.
3. **Simpler tests.** A stand-in provider in the API (code `000000`, its own Google page)
   replaces both the `fake-neon` build and the stubbed SDK suite. The e2e specs then drive the
   real auth routes.
4. **Account deletion can finish the job**, because the API holds a session it can use to
   delete the Neon user.

What stays the same: Neon Auth as the identity store, Google sign-in, the `user` table keyed
by Neon's user id, the JWT checks in `auth.py`, and the development issuer for tests.

What changes for the recruiter: they sign in with a password instead of waiting for a code
each time (section 4, "Signing in").

## 3. Decisions to confirm

| # | Decision | Recommendation |
|---|---|---|
| D1 | Move the Neon conversation to the API (first-party `parley_session` cookie) | Yes |
| D2 | Sign in with email and password, or Google. The emailed code stays as an option on the sign-in screen, and verifies the address once at sign-up | Decided by Naib on 2026-12-07 |
| D3 | Branches: `dev` for local work, `main` for the hosted pilot; add a `staging` branch only once there is a separate production | Yes |
| D4 | Google through Neon's shared credentials for now, so the consent screen names Neon | Yes for the first runs; our own OAuth client before inviting partners (section 6) |
| D5 | Neon's shared email sender for now; Resend as custom SMTP once the domain exists | Yes |
| D6 | Add "Delete account" to Settings in this change | Yes, it's small and it's on the launch checklist |
| D7 | Existing accounts, which have no password, set one through "Forgot password" or keep using a code | Yes. There are no partner accounts yet, only test ones on `dev` |

## 4. The design

### Signing in

- **Sign up:** name, email and a password (8 to 200 characters). Neon emails a six-digit code;
  entering it verifies the address and signs the person in. Signing up again with an address
  that never entered its code sends a fresh code when the password matches, and otherwise
  sends the person to sign in.
- **Sign in:** email and password. An address that was never verified gets a new code and the
  verify screen instead of an error.
- **Email me a code instead:** on the sign-in screen, for anyone who prefers it or has no
  password yet.
- **Forgot password:** an emailed code and a new password, then signed in. Other sessions for
  that account end.
- **Continue with Google:** unchanged for the recruiter.
- **A password set before the address was proven isn't kept.** Sign-up stores the password
  before the code is entered, so a stranger could sign up with someone else's address and wait.
  When the owner later proves the address by code or Google, Neon marks that same account
  verified and keeps the stranger's password. So the first sign-in by code or Google on an
  account Parley has no `user` row for (the row is made at every verified sign-in) removes the
  `credential` row in `neon_auth.account`, every other session, and the name sign-up chose.
  The owner can set a password with "Forgot password". In production a failure to reach
  `neon_auth` refuses the sign-in (503); elsewhere it's logged and sign-in goes on.
- **A reset doesn't keep a stranger's sign-up name either.** When the owner resets the password
  on such an account and then confirms the address with the code, the account is named from
  its address, in Parley's `user` row and in Neon Auth (`update-user` with the new session), so
  the stranger's name doesn't come back in the next session's token. If the rename fails, it's
  logged and sign-in goes on; only Neon's copy of the name stays behind.

Sessions renew while they're used, so a recruiter who opens Parley most days stays signed in.
Phase 1 records Neon's actual session lifetime and renewal in section 9.

### Routes

All under the API, reached by the browser on its own origin (Vite's proxy locally, a Render
rewrite of `/api/*` when hosted).

| Route | What it does | What the API asks Neon |
|---|---|---|
| `POST /api/auth/sign-up` `{name, email, password}` | Answers `code` (a code was emailed) or `sign-in` (the address already has an account) | `sign-up/email`; on a known address, `sign-in/email` to tell the cases apart |
| `POST /api/auth/verify` `{email, code}` | Verifies the address from sign-up and sets `parley_session`. After a reset on an account Parley has no row for, it also names the account from its address | `email-otp/verify-email` (needs sign-in after verification); after a reset, `update-user` |
| `POST /api/auth/sign-in` `{email, password}` | Sets `parley_session`. An unverified address answers `verify` and gets a fresh code | `sign-in/email`; on `email_not_confirmed`, `email-otp/send-verification-otp`, type `email-verification` |
| `POST /api/auth/code` `{email}` | Emails a sign-in code. Answers 202 whatever the address | `email-otp/send-verification-otp`, type `sign-in` |
| `POST /api/auth/code/sign-in` `{email, code}` | Signs in with the code and sets `parley_session` | `sign-in/email-otp` |
| `POST /api/auth/reset` `{email}` | Emails a reset code. Answers 202 whatever the address | `email-otp/send-verification-otp`, type `forget-password` |
| `POST /api/auth/reset` `{email, code, password}` | Sets the new password and signs in | `email-otp/reset-password`, then `sign-in/email` |
| `GET /api/auth/session` | `{user, expired}`, `Cache-Control: no-store`; clears a dead cookie | `get-session` (cached) |
| `POST /api/auth/sign-out` | Ends the session and clears the cookie | `sign-out` |
| `GET /api/auth/google?return=` | Starts Google: stores Neon's challenge and a CSRF state in short-lived cookies, redirects to Google | `sign-in/social` |
| `GET /api/auth/google/callback` | Checks the state, trades Neon's verifier and the challenge for a session, sets `parley_session`, redirects to the return path | `get-session?neon_auth_session_verifier=…` |
| `DELETE /api/me` | Also deletes the Neon user, falling back to `neon_auth."user"` when Neon refuses. That row is reached through `NEON_AUTH_DATABASE_URL`, or `DATABASE_URL` when it's unset (production). Locally `DATABASE_URL` is docker's Postgres, so until `NEON_AUTH_DATABASE_URL` names the `dev` branch, deletion leaves the Neon user (and its password) behind and logs it | `delete-user` |

Every call to Neon sends `Origin: APP_URL`, so each branch lists the app's origin as trusted.
Return paths must start with `/` and not `//`.

Wrong passwords and unknown addresses get the same answer ("That email and password don't
match."), and the code and reset routes answer the same whether or not the address has an
account, so the routes don't reveal who has signed up. Passwords are never logged and never
stored by Parley; Neon holds them.

### The session

- `parley_session` holds Neon's session token: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure`
  on https, expiring when Neon's session does.
- Each request with the cookie needs a verified identity. The API asks Neon for a JWT
  (`GET {auth}/token` with the session) and checks it with the existing `verify_token`, so the
  issuer, audience, key rotation and verified-email rules stay exactly as they are. The JWT is
  cached per session until a minute before it expires (Neon's last for 15 minutes), so a busy
  session costs one Neon call every 14 minutes.
- When Neon answers 5xx or can't be reached, the API answers 503 instead of signing the person
  out (the existing `AuthUnavailable`).
- `Authorization: Bearer` with a development token still works when `AUTH_DEV_ISSUER=true`,
  so the backend tests and Playwright's `openAs` don't change. A Neon JWT sent as a bearer is
  no longer accepted.

### CSRF

The cookie brings back the risk the bearer header didn't have. A POST, PUT, PATCH or DELETE
that carries `parley_session` must have an `Origin` matching `APP_URL`, or it gets 403. Requests
without the cookie (the one-click unsubscribe from mail providers, the Gmail callback) are
unaffected. `SameSite=Lax` is the second line.

### Limits

Sign-up, verify, sign-in, both code routes and reset get per-IP and per-address limits, the same shape as
Cellwise's (300 per 15 minutes per IP, 20 per 15 minutes per address), held in memory. Neon's
own limits apply behind them.

The IP is never read from `X-Forwarded-For`: Render's edge appends to the caller's own, so its
left end is the caller's to choose. uvicorn runs without `--forwarded-allow-ips='*'`, and the
limits read `CLIENT_IP_HEADER` (`CF-Connecting-IP` on Render, which Cloudflare overwrites), or
the connection's peer when it's unset or missing. Whether that header reaches the API through
the web origin's `/api` rewrite needs checking after the first deploy.

### The stand-in

`AUTH_STAND_IN=true` swaps Neon for an in-memory provider: any address, passwords hashed with
scrypt, the code is always `000000` for sign-up, sign-in and reset, and Google is a page served
by the API with Approve and Cancel. Production refuses to
start with it on. Playwright's sign-in specs run against it.

### The web app

- `web/src/lib/auth/neon.ts` is replaced by a small client for the routes above, with
  `fetch` on the same origin. `@neondatabase/neon-js` and `VITE_NEON_AUTH_URL` go.
- Sign-up gains a password field and sign-in becomes email and password, with "Email me a
  code instead", "Forgot password" and Google. A new reset screen takes the code and the new
  password. The screens keep their layout, and errors come from the API's problem responses
  (wrong password, wrong or expired code, too many attempts, rate limited, unavailable).
- `VITE_AUTH_PROVIDER=dev` and its demo-account picker stay for local work.
- `web/e2e/neon/` runs the production screens against the API's stand-in;
  `web/e2e/neon-sdk/` and the `fake-neon` build are deleted.

### Settings

A "Delete account" control with a typed confirmation, calling `DELETE /api/me`, then signing
out to the home page.

## 5. Neon configuration

Run by Claude with `neonctl` on the `parley` project once the code works locally.

- **`dev`:** keep `http://parley.localhost` trusted and localhost allowed. Set the application
  name to Parley, so the code emails say Parley. Turn on "revoke sessions on password reset".
  Email and password, verification by code and sign-in after verification are already on.
- **`main`:** add the hosted app's origin as trusted once the Render address exists, turn
  localhost off, set the application name, turn on "revoke sessions on password reset", and
  confirm email and password, verification by code and sign-in after verification are on. Until there's a hosted address, `main` stays as it is.
- Both: the organization plugin stays as it is; Parley ignores it.

## 6. What Naib does

Nothing is needed to build and test this locally against `dev`. For the hosted pilot:

1. **Google OAuth client for sign-in** (before inviting partners): in a Google Cloud project,
   an OAuth consent screen named Parley with `openid`, `email` and `profile`, a Web client with
   one redirect URI per branch, `{auth URL}/callback/google`, and the client id and secret
   pasted into Neon for that branch. Gmail sending is a separate client with its own restricted
   scopes, which can live in the same project.
2. **Custom email sender** (once the domain exists): Resend with the domain's DKIM, SPF and
   DMARC records, entered as SMTP in Neon's Auth settings.

## 7. How it's built

The workflow runs these phases in order on `main`'s working tree, one agent each, and stops at
the first phase that fails its checks. Nothing is committed or pushed by the workflow; Claude
reviews the diff and commits after it.

1. **Protocol check against `dev`.** A Python script (`scripts/neon_auth_check.py`) calls each
   endpoint the API will use, with `Origin: http://parley.localhost`. Codes are made readable by
   rewriting their stored hash to a known code (the method in the auth notes:
   `neon_auth.verification`, `base64url(sha256(code))` plus the attempts suffix). It walks
   sign-up with a password, verify, sign-in with the password, a wrong password, sign-up again
   on the same address, sign-in by code, a password reset (and whether the old session ends),
   reading the session and its lifetime, minting and verifying a JWT with `auth.py`, starting
   Google and reading the challenge cookie, sign-out, and deleting the user. It writes what each call needs and returns into section 9 of this document. If a
   call behaves differently from section 4, the workflow stops here.
2. **API.** `app/identity.py` (the Neon provider and the stand-in), `app/routes/auth.py` (the
   routes, password and code sign-in alike), cookie sessions in `current_user`, the Origin check, the limits, deletion, the
   settings (`AUTH_STAND_IN`, production refusals) and tests for each, including a faked Neon
   server for the provider. `make check` passes.
3. **Web.** The new client, the screens wired to it (password sign-in and sign-up, code sign-in,
   the reset screen), the Settings control, the SDK removed,
   the e2e sign-in specs moved to the stand-in, the SDK suite deleted. `make check` passes.
4. **End to end.** `make e2e` passes, and `make neon-check` (the script from phase 1, now
   driving the API's own provider) passes against `dev`.
5. **Review.** Two independent reviews of the diff: one for security (session handling,
   CSRF, redirects, cookie flags, error leaks, stand-in and dev issuer reachable in production),
   one for correctness against this document. Confirmed findings are fixed and checks re-run.
6. **Docs.** README's Signing in section, `.env.example`, `.docs/data-model.md` and
   `.docs/plan.md` decision 2 updated; this document's status set to built.

After the workflow, Claude applies the `dev` settings in section 5, runs a browser sign-in on
`parley.localhost` with a real code from the rewritten hash, and reports.

## 8. Risks and open questions

- **Better Auth's REST surface isn't a published contract.** Phase 1 pins what the API relies
  on, and `make neon-check` is the way to notice a change. Cellwise relies on the same
  endpoints through Neon's SDK.
- **Google can't be checked by script**, only by hand on a hosted app or locally with a real
  account.
- **Neon's shared sender** may land in spam and its limits are unknown; fine for the first
  runs, not for partners.
- **One process holds the caches and limits.** Fine for one API instance on Render; more
  instances would need them in Postgres.

## 9. Protocol notes

Recorded on 2026-12-07 by `scripts/neon_auth_check.py` against `dev`
(`https://ep-lingering-pine-bewzbzg8.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth`), with a
throwaway address on example.com that the script deletes at the end. All 16 of its checks
passed. Since phase 4 the script drives the API's own provider (`app.identity.Neon`) rather
than raw HTTP, so these notes are the record of the protocol and `make neon-check` is the check
that it still holds (it needs the neon CLI signed in and network access;
`ARGS="--json PATH"` writes the checks and notes).

### What every call needs

- **`Origin`** set to a trusted origin. `http://parley.localhost` works on `dev`; any other
  answers `403 {"code": "INVALID_ORIGIN"}`. Neon echoes the origin in
  `Access-Control-Allow-Origin` with credentials allowed.
- **JSON bodies** on POST. Errors come back as `{"message", "code"}` with the codes listed
  below.
- **The session**, where one is needed, as the cookie `__Secure-neon-auth.session_token` sent on
  its own. Its value is `<token>.<signature>`, URL-encoded (about 80 characters). The bare
  `token` (32 characters) that the JSON bodies return isn't enough:
  `Authorization: Bearer <token>` on `get-session` answers `200 null`. So `parley_session`
  has to carry the signed cookie value from `Set-Cookie`.
- No rate limit showed up: eleven `sign-in/email` calls from one address within about ten
  seconds all answered normally. Neon's limits are still unknown, and they'll see every
  request coming from the API's one IP.

### The calls

| Call | Sends | Answers |
|---|---|---|
| `POST sign-up/email` | `{name, email, password}` | `200 {token: null, user}`, no cookie. A new address gets a code (`email-verification`). An address that already has an account, verified or not, also gets `200` with a made-up user (new random `id`, `emailVerified: false`, `role: null`), no code, and no change to the real account |
| `POST sign-in/email` | `{email, password}` | `200 {redirect: false, token, user}` and the session cookie. Wrong password or unknown address: `401 INVALID_EMAIL_OR_PASSWORD`, identical bodies. Right password on an unverified address: `403 EMAIL_NOT_VERIFIED`, no code sent (`sendVerificationEmailOnSignIn` is off). Wrong password on an unverified address: the same `401` as any wrong password |
| `POST email-otp/send-verification-otp` | `{email, type}`, type `email-verification`, `sign-in` or `forget-password` | `200 {success: true}` for every address, known or not |
| `POST email-otp/verify-email` | `{email, otp}` | `200 {status: true, token, user}` and the session cookie (sign-in after verification is on). Wrong code: `400 INVALID_OTP` |
| `POST sign-in/email-otp` | `{email, otp}` | `200 {token, user}` and the session cookie. On an address with no account it creates a verified account with no password |
| `POST email-otp/reset-password` | `{email, otp, password}` | `200 {success: true}`, no cookie, so the API signs in afterwards with the new password, as section 4 already plans. The old password then answers `401` |
| `GET get-session` | the session cookie; `?disableCookieCache=true` is accepted | `200 {session: {id, token, userId, expiresAt, createdAt, updatedAt, ...}, user}`, `Cache-Control: no-store`, and a JWT in the `set-auth-jwt` header. With no session, or one that has ended, `200 null` and the cookies cleared |
| `GET token` | the session cookie | `200 {token}`, an EdDSA JWT |
| `POST sign-out` | the session cookie, body `{}` | `200 {success: true}`; clears `session_token`, `session_data` and `dont_remember`. The old cookie then gets `200 null` from `get-session` |
| `POST sign-in/social` | `{provider: "google", callbackURL}` | `200 {url, redirect: true}` and two cookies (below) |
| `POST delete-user` | a fresh session, body `{}` | `404` with an empty body. The endpoint isn't enabled on Neon |
| `POST update-user` | the session cookie, body `{name}` | From Better Auth's source, not yet recorded on `dev`: `200 {status: true}` and the session cookie set again. An `email` in the body answers `400 EMAIL_CAN_NOT_BE_UPDATED`, and a body with nothing to change `400` |

Every code-checking call allows three wrong codes; the fourth answers
`403 TOO_MANY_ATTEMPTS` and the code is spent, so a new one has to be sent.

### Codes

Each code is a row in `neon_auth.verification`, kept for 300 seconds. The value is
`base64url(sha256(code))`, unpadded (43 characters), then `:<attempts>`, starting at `:0`:

- sign-up and `email-verification`: `email-verification-otp-<email>`
- `sign-in`: `sign-in-otp-<email>`
- `forget-password`: `forget-password-otp-<email>`

### The session

- **Cookies.** Neon sets `__Secure-neon-auth.session_token` with `Max-Age=604800`, `Path=/`,
  `HttpOnly`, `Secure`, `SameSite=None` and `Partitioned`. `session_data` (Better Auth's cookie
  cache) is never set, only cleared on sign-out, so the cache looks off.
- **Lifetime.** Seven days from sign-in.
- **Renewal.** Once more than a day of the seven has gone, the next `get-session` or `token`
  call moves the expiry back to seven days from now and sends the cookie again with
  `Max-Age=604800`. The token doesn't change. A read with 23 hours used didn't renew; one with
  25 hours did. So a session always survives a gap of up to six days without use.
- **Password reset.** A session opened before the reset still answers `get-session`
  afterwards, because `revokeSessionsOnPasswordReset` is off on `dev`. Section 5 turns it on.
- **JWT.** EdDSA with a `kid`, 900 seconds (`exp - iat`). Its claims are `sub`, `id`, `email`,
  `emailVerified`, `name`, `role`, `banned`, `banReason`, `banExpires`, `createdAt`,
  `updatedAt`, `iss` and `aud`. `app.auth.verify_token` accepted it with `NEON_AUTH_URL` set to
  the `dev` URL, and `sub` matched the Neon user id.

### Google

- `sign-in/social` doesn't answer a Google URL. It answers Neon's own
  `{auth}/sign-in/social/init?token=…` and sets `__Secure-neon-auth.session_challenge` and a
  misspelled twin, `__Secure-neon-auth.session_challange`, both `Max-Age=600` with the same
  flags as the session cookie. The API should store whichever one is present.
- Opening the init URL with no cookies, as the browser will after the API's redirect, answers
  `302` to `accounts.google.com` with PKCE (`code_challenge`), scope `openid email profile`, and
  `redirect_uri` set to Neon's shared callback,
  `https://neonauth.c-9.us-east-2.aws.neon.tech/auth/oauth/callback/google`.
- The return leg (Neon redirecting to `callbackURL` with `neon_auth_session_verifier`, then
  `get-session` with the verifier and the challenge cookie) needs a real Google account, so the
  script can't check it. It's covered by the browser run after the workflow.

### Deleting a user

`delete-user` answers `404`, so the fallback in section 4 is the only route: delete the row
from `neon_auth."user"`. That cascades: the script found no sessions or accounts left without
a user. The API's database role needs `DELETE` on `neon_auth."user"`, and, for removing a
password set before the address was proven (section 4), `DELETE` on `neon_auth.account` and
`neon_auth.session` and `UPDATE` on `neon_auth."user"`. On `dev` the connection string's role is
`neondb_owner`, which has them; production's `DATABASE_URL` should use the same role.

### Where this differs from section 4

None of these stops the design. Phase 2 should build them in:

1. **Sign-up can't tell a known address from a new one.** `sign-up/email` answers `200` either
   way and sends no code to an address that already has an account. The route can tell the
   cases apart by calling `sign-in/email` with the same password first:
   - `200`: the account exists and is verified. Answer `sign-in` (and sign out the Neon
     session that call opened).
   - `403 EMAIL_NOT_VERIFIED`: it exists and was never verified. Send an
     `email-verification` code and answer `code`.
   - `401`: either no account exists or the password is wrong. Call `sign-up/email`, then
     `sign-in/email` again. A `403` means the account is new and its code has been sent, so
     answer `code`. A `401` means the address belongs to someone with a different password,
     so answer `sign-in`.
2. **The unverified error is `EMAIL_NOT_VERIFIED` (403)**, not `email_not_confirmed`.
3. **`parley_session` must hold the signed cookie value**, not the `token` field from the
   JSON. When Neon sends the cookie again on renewal, the API should copy its new expiry onto
   `parley_session`.
4. **A JWT also comes back on every `get-session`** in `set-auth-jwt`, so a session check and
   a token refresh can share one call. `GET token` works as planned too, and it also renews
   the session.
5. **Code sign-in creates accounts.** `sign-in/email-otp` on an unknown address makes a
   verified account with no password. That's the same outcome as sign-up followed by
   verification, so it doesn't break anything, but it is a second way to sign up.
6. **Old sessions survive a reset until "revoke sessions on password reset" is on**
   (section 5). Until then, "Other sessions for that account end" doesn't hold on `dev`.
7. **Google starts at Neon's init URL**, and it works without Neon's cookies in the browser.
   With Neon's shared credentials, the redirect URI is Neon's shared callback, not
   `{auth URL}/callback/google`. The redirect URI for our own OAuth client (section 6) still
   needs confirming when that client is set up.
