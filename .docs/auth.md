# Sign-in

How recruiters sign in to Parley: Neon Auth holds the accounts, and the API holds the
conversation with Neon, so the browser only ever talks to Parley. Section 5 lists the Neon
settings still to change, and section 9 records the Neon protocol the API relies on.

## 1. How it fits together

- **Neon Auth** (Better Auth, run by Neon) keeps the users, passwords, sessions and verification
  codes in the `neon_auth` schema of the same Neon database as Parley's tables. The `parley`
  Neon project (`patient-mode-21167986`) has two branches, both with Neon Auth on:

  | Branch | Used for | Auth URL host | Trusted domains | Localhost |
  |---|---|---|---|---|
  | `main` | Production | `ep-broad-sound-be9vgz2a.neonauth…` | none yet | allowed |
  | `dev` | Local work and `make neon-check` | `ep-lingering-pine-bewzbzg8.neonauth…` | `http://parley.localhost` | allowed |

  On both: email and password with verification by code, sign-in after verification, Google
  through Neon's shared credentials, Neon's shared email sender (`auth@mail.myneon.app`, sent
  as "Neon Auth"), and the organization plugin on, which Parley ignores.
- **The API talks to Neon** (`api/app/identity.py`, `api/app/routes/auth.py`). The web app calls
  the routes under `/api/auth`, and the API keeps Neon's session in a first-party
  `parley_session` cookie. For each request it gets the session's JWT from Neon and verifies it
  in `api/app/auth.py`, then finds or creates the recruiter's `user` row by the JWT's `sub`.
- **Tests never call Neon.** `AUTH_STAND_IN=true` swaps Neon for an in-memory stand-in
  (section 4), and `AUTH_DEV_ISSUER=true` lets the API trust tokens signed by a local Ed25519
  key, which the backend tests and Playwright's `openAs` use. Production refuses to start with
  either on. `make neon-check` checks the real protocol against the `dev` branch (section 8).
- **Gmail is separate.** Google sign-in asks only for `openid`, `email` and `profile`.
  Connecting Gmail for sending and reading replies is its own OAuth grant with restricted scopes
  (`integrations.md`, The recruiter's mailbox).

## 2. Why the API holds the session

1. **A cookie on Neon's domain would be third-party.** Once the app runs on its own domain,
   Neon's cookie sits on `*.neonauth.…neon.tech`, a different site. Safari blocks third-party
   cookies by default and Firefox partitions them, so sign-in could fail to stick. A
   first-party cookie the API sets avoids that, the way Cellwise does it.
2. **One place holds the protocol.** The web app doesn't depend on Neon's beta SDK
   (`@neondatabase/neon-js` is gone). The API pins the handful of Better Auth endpoints it calls
   and tests them in one module.
3. **Simpler tests.** The stand-in replaces a fake Neon client build and a stubbed-SDK suite, and
   the e2e specs drive the real auth routes.
4. **Account deletion can finish the job**, because the API can remove the Neon user too.

## 3. Decisions

| # | Decision | Status |
|---|---|---|
| D1 | The API talks to Neon and keeps a first-party `parley_session` cookie | Built |
| D2 | Sign in with email and password, an emailed code, or Google. A code verifies the address once at sign-up | Decided by Naib on 2026-12-07; built |
| D3 | Branches: `dev` for local work, `main` for the hosted pilot; a `staging` branch only once there's a separate production | In place |
| D4 | Google through Neon's shared credentials for the first runs, so the consent screen names Neon; Parley's own OAuth client before inviting partners | Own client still to set up (section 6) |
| D5 | Neon's shared email sender for the first runs; Resend as custom SMTP once the domain exists | Resend still to set up (section 6) |
| D6 | Delete account in Settings, with a typed confirmation | Built |
| D7 | Accounts made before passwords existed set one through Forgot password, or keep using a code | In place |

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
  that account end once "revoke sessions on password reset" is on in Neon (section 5).
- **Continue with Google.**
- **A password set before the address was proven isn't kept.** Sign-up stores the password
  before the code is entered, so a stranger could sign up with someone else's address and wait.
  When the owner later proves the address by code or Google, Neon marks that same account
  verified and keeps the stranger's password. So the first sign-in by code or Google on an
  account Parley has no `user` row for (the row is made at every verified sign-in) removes the
  `credential` row in `neon_auth.account`, every other session, and the name sign-up chose.
  The owner can set a password with Forgot password. In production a failure to reach
  `neon_auth` refuses the sign-in (503); elsewhere it's logged and sign-in goes on.
- **A reset doesn't keep a stranger's sign-up name either.** When the owner resets the password
  on such an account and then confirms the address with the code, the account is named from
  its address, in Parley's `user` row and in Neon Auth (`update-user` with the new session), so
  the stranger's name doesn't come back in the next session's token. If the rename fails, it's
  logged and sign-in goes on; only Neon's copy of the name stays behind.

A session lasts seven days and renews while it's used, so a recruiter who opens Parley at least
once every six days stays signed in (section 9, The session).

### Routes

All under the API, reached by the browser on its own origin (Vite's proxy locally, a Render
rewrite of `/api/*` when hosted). Every other route under `/api` needs the session too, except
health, unsubscribe and the development routes (which answer 404 unless `AUTH_DEV_ISSUER=true`).

| Route | What it does | What the API asks Neon |
|---|---|---|
| `POST /api/auth/sign-up` `{name, email, password}` | Answers `code` (a code was emailed) or `sign-in` (the address already has an account) | `sign-up/email`, with `sign-in/email` to tell the cases apart (section 9, note 1) |
| `POST /api/auth/verify` `{email, code}` | Verifies the address from sign-up and sets `parley_session`. After a reset on an account Parley has no row for, it also names the account from its address | `email-otp/verify-email`; after a reset, `update-user` |
| `POST /api/auth/sign-in` `{email, password}` | Sets `parley_session`. An unverified address answers `verify` and gets a fresh code | `sign-in/email`; on `EMAIL_NOT_VERIFIED`, `email-otp/send-verification-otp`, type `email-verification` |
| `POST /api/auth/code` `{email}` | Emails a sign-in code. Answers 202 whatever the address | `email-otp/send-verification-otp`, type `sign-in` |
| `POST /api/auth/code/sign-in` `{email, code}` | Signs in with the code and sets `parley_session` | `sign-in/email-otp` |
| `POST /api/auth/reset` `{email}` | Emails a reset code. Answers 202 whatever the address | `email-otp/send-verification-otp`, type `forget-password` |
| `POST /api/auth/reset` `{email, code, password}` | Sets the new password and signs in | `email-otp/reset-password`, then `sign-in/email` |
| `GET /api/auth/session` | `{user, expired}`, `Cache-Control: no-store`; clears a dead cookie | `get-session` (cached) |
| `POST /api/auth/sign-out` | Ends the session and clears the cookie | `sign-out` |
| `GET /api/auth/google?return=` | Starts Google: stores Neon's challenge and a CSRF state in short-lived cookies, redirects to Neon's init URL | `sign-in/social` |
| `GET /api/auth/google/callback` | Checks the state, trades Neon's verifier and the challenge for a session, sets `parley_session`, redirects to the return path | `get-session?neon_auth_session_verifier=…` |
| `DELETE /api/me` | Deletes the account (`data-model.md` section 6) and the Neon user, through `neon_auth."user"` because Neon's `delete-user` isn't enabled | direct SQL (section 9, Deleting a user) |

Every call to Neon sends `Origin: APP_URL`, so each branch lists the app's origin as trusted.
Return paths must start with `/` and not `//`. Google and Gmail come back to the web origin the
recruiter started on when it's `APP_URL` or one of `TRUSTED_ORIGINS`, and to `APP_URL`
otherwise (`deploy.md`, Configuration).

Wrong passwords and unknown addresses get the same answer ("That email and password don't
match."), and the code and reset routes answer the same whether or not the address has an
account, so the routes don't reveal who has signed up. Passwords are never logged and never
stored by Parley; Neon holds them, and their hashes can't be moved out of Neon Auth later.

### The session

- `parley_session` holds Neon's signed session cookie value: `HttpOnly`, `SameSite=Lax`,
  `Path=/`, `Secure` on https, expiring when Neon's session does. When Neon renews the session,
  the API copies the new expiry onto `parley_session`.
- Each request with the cookie needs a verified identity. The API asks Neon for a JWT with the
  session and checks it with `verify_token`: EdDSA against
  `{NEON_AUTH_URL}/.well-known/jwks.json`, with `iss` and `aud` the auth URL's origin, the key
  set cached and fetched again on an unknown `kid`, and `emailVerified` required. The JWT is
  cached per session until a minute before it expires (Neon's last 15 minutes), so a busy
  session costs one Neon call every 14 minutes.
- A session Neon no longer knows is a 401. When Neon answers 5xx or can't be reached, the API
  answers 503 instead of signing the person out (`AuthUnavailable`).
- `Authorization: Bearer` with a development token works only when `AUTH_DEV_ISSUER=true`. A
  Neon JWT sent as a bearer is refused.

### CSRF

A POST, PUT, PATCH or DELETE that carries `parley_session` must have an `Origin` of `APP_URL` or
one of `TRUSTED_ORIGINS`, or it gets 403. Requests without the cookie (the one-click unsubscribe
from mail providers, the Gmail callback) are unaffected. `SameSite=Lax` is the second line, and
CORS allows the web origin only.

### Limits

Sign-up, verify, sign-in, both code routes, reset and starting Google each count one attempt
against the caller's IP (300 per 15 minutes) and, where there is one, the address (20 per 15
minutes), the same shape as Cellwise's. Past either, the route answers 429 with `Retry-After`
before Neon is asked (`api/app/limits.py`). The counts are held in memory, which is right for
one API instance. Neon's own limits apply behind them.

The IP is never read from `X-Forwarded-For`: Render's edge appends to the caller's own, so its
left end is the caller's to choose. uvicorn runs without `--forwarded-allow-ips='*'`, and the
limits read `CLIENT_IP_HEADER` (`CF-Connecting-IP` on Render, which Cloudflare overwrites), or
the connection's peer when it's unset or missing. Whether that header reaches the API through
the web origin's `/api` rewrite needs checking after the first deploy (`deploy.md`).

### The stand-in

`AUTH_STAND_IN=true` swaps Neon for an in-memory provider: any address, passwords hashed with
scrypt, the code is always `000000` for sign-up, sign-in and reset, and Google is a page served
by the API with Approve and Cancel. Accounts disappear when the API restarts. Production refuses
to start with it on. Playwright's `neon` project (`web/e2e/neon/`) runs the production sign-in
screens against it (`testing.md`, Product flows).

### The web app

- `web/src/lib/auth/neon.ts` is a small client for the routes above, with `fetch` on the same
  origin.
- The sign-in screens offer email and password, Email me a code instead, Forgot password and
  Google; sign-up takes a name, email and password, and a reset screen takes the code and the
  new password. Errors come from the API's problem responses (wrong password, wrong or expired
  code, too many attempts, rate limited, unavailable).
- `VITE_AUTH_PROVIDER=dev` and its demo-account picker are for local work. A production build
  drops the development adapter (`__DEV_AUTH__`), and `make image-check` checks the bundle holds
  none of it.
- Settings has Delete account with a typed confirmation, calling `DELETE /api/me` and then
  signing out to the home page.

## 5. Neon configuration

Still to do, with `neonctl` on the `parley` project. Until then "other sessions end" after a
reset doesn't hold (section 9, note 6).

- **`dev`:** keep `http://parley.localhost` trusted and localhost allowed. Set the application
  name to Parley, so the code emails say Parley. Turn on "revoke sessions on password reset".
  Email and password, verification by code and sign-in after verification are already on.
- **`main`:** add the hosted app's origins as trusted (`https://parleyhq.ai`, and the
  onrender.com web origin while it's in `TRUSTED_ORIGINS`), turn localhost off, set the
  application name, turn on "revoke sessions on password reset", and confirm email and
  password, verification by code and sign-in after verification are on.
- Both: the organization plugin stays as it is; Parley ignores it.

## 6. Before inviting partners

Nothing here is needed to build and test locally against `dev`. For the hosted pilot, both
steps are written out in `deploy.md` (Sign-in under Parley's name):

1. **Parley's own Google OAuth client for sign-in** (D4): a consent screen named Parley with
   `openid`, `email` and `profile`, a Web client with one redirect URI per branch, and the
   client id and secret entered in Neon for that branch. Gmail sending is a separate client with
   its own restricted scopes, in the same Google Cloud project.
2. **A custom email sender** (D5): Resend on the domain, with its DKIM, SPF and DMARC records,
   entered as SMTP in Neon's Auth settings.

## 7. Risks and open questions

- **Better Auth's REST surface isn't a published contract.** Section 9 pins what the API relies
  on, and `make neon-check` is the way to notice a change. Cellwise relies on the same
  endpoints through Neon's SDK.
- **Google can't be checked by script**, only by hand on a hosted app or locally with a real
  account.
- **Neon's shared sender** may land in spam and its limits are unknown; fine for the first
  runs, not for partners.
- **One process holds the caches and limits.** Fine for one API instance on Render; more
  instances would need them in Postgres.
- **Local deletion needs `NEON_AUTH_DATABASE_URL`.** Locally `DATABASE_URL` is Docker's
  Postgres, so until `NEON_AUTH_DATABASE_URL` names the `dev` branch, deleting an account (and
  clearing a password set before the address was proven) leaves the Neon user behind and logs
  it. In production `DATABASE_URL` is the branch Neon Auth runs on.

## 8. Checking the protocol

`make neon-check` (`scripts/neon_auth_check.py`) drives the API's own Neon provider
(`app.identity.Neon`) against the `dev` branch, with `Origin: http://parley.localhost` and a
throwaway address on example.com that it deletes at the end. Codes are made readable by
rewriting their stored hash to a known code (section 9, Codes). It walks sign-up with a
password, verify, sign-in with the password, a wrong password, sign-up again on the same
address, sign-in by code, a password reset and whether the old session ends, reading the
session and its lifetime, minting and verifying a JWT with `auth.py`, starting Google and
reading the challenge cookie, sign-out, and deleting the user. It needs the neon CLI signed in
and network access; `ARGS="--json PATH"` writes the checks and notes.

## 9. Protocol notes

Recorded on 2026-12-07 by `scripts/neon_auth_check.py` against `dev`
(`https://ep-lingering-pine-bewzbzg8.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth`), when it
still called Neon over raw HTTP. All 16 of its checks passed then. These notes are the record of
the protocol, and `make neon-check` is the check that it still holds.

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
| `POST email-otp/reset-password` | `{email, otp, password}` | `200 {success: true}`, no cookie, so the API signs in afterwards with the new password. The old password then answers `401` |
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
  flags as the session cookie. The API stores whichever one is present.
- Opening the init URL with no cookies, as the browser does after the API's redirect, answers
  `302` to `accounts.google.com` with PKCE (`code_challenge`), scope `openid email profile`, and
  `redirect_uri` set to Neon's shared callback,
  `https://neonauth.c-9.us-east-2.aws.neon.tech/auth/oauth/callback/google`.
- The return leg (Neon redirecting to `callbackURL` with `neon_auth_session_verifier`, then
  `get-session` with the verifier and the challenge cookie) needs a real Google account, so the
  script can't check it.

### Deleting a user

`delete-user` answers `404`, so the API deletes the row from `neon_auth."user"` instead. That
cascades: the script found no sessions or accounts left without a user. The API's database
role needs `DELETE` on `neon_auth."user"`, and, for removing a password set before the address
was proven (section 4), `DELETE` on `neon_auth.account` and `neon_auth.session` and `UPDATE` on
`neon_auth."user"`. On `dev` the connection string's role is `neondb_owner`, which has them.
In production the API checks these rights at startup and refuses to start without them
(`deploy.md`, Configuration).

### Where the protocol differed from the first design

The API is built around each of these:

1. **Sign-up can't tell a known address from a new one.** `sign-up/email` answers `200` either
   way and sends no code to an address that already has an account. The route tells the cases
   apart by calling `sign-in/email` with the same password first:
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
   JSON, and takes Neon's new expiry when Neon sends the cookie again on renewal.
4. **A JWT also comes back on every `get-session`** in `set-auth-jwt`, so a session check and
   a token refresh can share one call. `GET token` works too, and it also renews the session.
5. **Code sign-in creates accounts.** `sign-in/email-otp` on an unknown address makes a
   verified account with no password. That's the same outcome as sign-up followed by
   verification, so it doesn't break anything, but it is a second way to sign up.
6. **Old sessions survive a reset until "revoke sessions on password reset" is on**
   (section 5).
7. **Google starts at Neon's init URL**, and it works without Neon's cookies in the browser.
   With Neon's shared credentials, the redirect URI is Neon's shared callback, not
   `{auth URL}/callback/google`. The redirect URI for Parley's own OAuth client (section 6)
   still needs confirming by a real sign-in when that client is set up.
