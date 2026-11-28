/* A stand-in for Neon Auth's HTTP endpoints, for the "neon-sdk" Playwright project. That copy of
   the web app (:8035) is built with the real adapter (src/lib/auth/neon.ts) and the real
   @neondatabase/neon-js SDK, pointed at NEON_AUTH_URL below, an address that only exists inside
   these specs. Every request the SDK sends there is answered here through page.route, which is
   allowed because Neon is an external service; the Parley API behind /api stays real.

   The answers are shaped like Better Auth's (Neon Auth is managed Better Auth), as of
   better-auth 1.7 with the jwt and email-otp plugins:
   - POST /email-otp/send-verification-otp {email, type}       -> {success: true}
   - POST /sign-in/email-otp {email, otp, name?}               -> {token, user}, sets the session
   - POST /sign-in/social {provider, callbackURL}              -> {url, redirect: true}
   - GET  /get-session[?neon_auth_session_verifier=...]       -> {session, user} or null, with the
     JWT in a `set-auth-jwt` header that CORS exposes
   - POST /sign-out                                            -> {success: true}
   Refusals are Better Auth's: {code, message} with its status (400 INVALID_OTP "Invalid OTP",
   400 OTP_EXPIRED "OTP expired", 429 for the rate limiter).

   The JWT is minted by the e2e API's dev issuer (POST /api/dev/token), so the token the SDK hands
   the app is one the real API accepts. The code is always CODE and EXPIRED_CODE has expired; an
   address whose local part ends in +ratelimited is refused with a 429.

   The session lives here, per page, in place of Neon's cookie on the auth domain: one page is one
   browser. Every request is recorded, so specs can assert the exact calls the SDK made, and a
   request to a path this stand-in doesn't know is answered 404 and fails the spec. */

import { expect, type APIRequestContext, type Page, type Request, type Route } from "@playwright/test";

import { API_URL } from "../helpers";

export const NEON_AUTH_ORIGIN = "https://auth.parley-e2e.test";
export const NEON_AUTH_URL = `${NEON_AUTH_ORIGIN}/neondb/auth`;
export const CODE = "424242";
export const EXPIRED_CODE = "000000";
export const GOOGLE_ACCOUNT = { email: "robin.google@example.com", name: "Robin Okafor" } as const;
const VERIFIER_PARAM = "neon_auth_session_verifier";

export type NeonCall = {
  method: string;
  /** The path under NEON_AUTH_URL, like "/get-session". */
  path: string;
  query: Record<string, string>;
  body: Record<string, unknown> | null;
  /** The headers the browser sent, lower-cased. */
  headers: Record<string, string>;
};

type User = { id: string; email: string; name: string };

export class FakeNeonAuth {
  readonly calls: NeonCall[] = [];
  readonly unknown: string[] = [];
  /** Every JWT handed out in a set-auth-jwt header, oldest first. */
  readonly issued: string[] = [];
  /** When true, every request fails as if Neon were down (no answer at all). */
  down = false;

  private session: User | null = null;
  private readonly users = new Map<string, User>();
  private readonly verifiers = new Map<string, User>();

  constructor(private readonly request: APIRequestContext) {}

  async install(page: Page): Promise<void> {
    await page.route(`${NEON_AUTH_ORIGIN}/**`, (route) => this.handle(route));
  }

  /** The calls to one endpoint, in order. */
  callsTo(method: string, path: string): NeonCall[] {
    return this.calls.filter((call) => call.method === method && call.path === path);
  }

  /** The most recent JWT this stand-in handed out. */
  latestJwt(): string {
    const jwt = this.issued.at(-1);
    expect(jwt, "the SDK never fetched a session").toBeTruthy();
    return jwt as string;
  }

  private async handle(route: Route): Promise<void> {
    const request = route.request();
    const cors = corsHeaders(request);
    if (request.method() === "OPTIONS") {
      await route.fulfill({ status: 204, headers: cors });
      return;
    }
    const url = new URL(request.url());
    const path = url.pathname.startsWith("/neondb/auth") ? url.pathname.slice("/neondb/auth".length) : url.pathname;
    const call: NeonCall = {
      method: request.method(),
      path,
      query: Object.fromEntries(url.searchParams),
      body: parseBody(request),
      headers: await request.allHeaders(),
    };
    this.calls.push(call);
    if (this.down) {
      await route.abort("connectionrefused");
      return;
    }

    const json = (status: number, body: unknown, extra: Record<string, string> = {}) =>
      route.fulfill({ status, headers: { ...cors, "content-type": "application/json", ...extra }, body: JSON.stringify(body) });

    const key = `${call.method} ${path}`;
    const body = call.body ?? {};
    switch (key) {
      case "POST /email-otp/send-verification-otp": {
        const email = String(body.email ?? "").toLowerCase();
        if (/\+ratelimited@/.test(email)) return json(429, { message: "Too many requests. Please try again later." });
        return json(200, { success: true });
      }
      case "POST /sign-in/email-otp": {
        const email = String(body.email ?? "").toLowerCase();
        const otp = String(body.otp ?? "");
        if (otp === EXPIRED_CODE) return json(400, { code: "OTP_EXPIRED", message: "OTP expired" });
        if (otp !== CODE) return json(400, { code: "INVALID_OTP", message: "Invalid OTP" });
        let user = this.users.get(email);
        if (!user) {
          // Better Auth uses `name` only when this code creates the account.
          user = { id: `neon-user-${this.users.size + 1}`, email, name: typeof body.name === "string" ? body.name : "" };
          this.users.set(email, user);
        }
        this.session = user;
        return json(200, { token: opaqueToken(user), user: userBody(user) });
      }
      case "POST /sign-in/social": {
        const callback = new URL(String(body.callbackURL ?? "/"));
        // Google itself is skipped: Neon would send the browser to Google and back to its own
        // callback, which redirects to callbackURL with a one-time verifier for the session.
        const verifier = `verifier-${this.verifiers.size + 1}`;
        let user = this.users.get(GOOGLE_ACCOUNT.email);
        if (!user) {
          user = { id: `neon-user-${this.users.size + 1}`, ...GOOGLE_ACCOUNT };
          this.users.set(user.email, user);
        }
        this.verifiers.set(verifier, user);
        callback.searchParams.set(VERIFIER_PARAM, verifier);
        return json(200, { url: callback.toString(), redirect: true });
      }
      case "GET /get-session": {
        const verifier = call.query[VERIFIER_PARAM];
        if (verifier) {
          const user = this.verifiers.get(verifier);
          this.verifiers.delete(verifier);
          if (user) this.session = user;
        }
        if (!this.session) return json(200, null);
        const jwt = await this.mint(this.session);
        return json(
          200,
          {
            session: {
              id: `session-${this.session.id}`,
              token: opaqueToken(this.session),
              userId: this.session.id,
              expiresAt: new Date(Date.now() + 7 * 86_400_000).toISOString(),
            },
            user: userBody(this.session),
          },
          { "set-auth-jwt": jwt, "access-control-expose-headers": "set-auth-jwt" },
        );
      }
      case "POST /sign-out":
        this.session = null;
        return json(200, { success: true });
      default:
        this.unknown.push(key);
        return json(404, { message: "Not found" });
    }
  }

  private async mint(user: User): Promise<string> {
    const response = await this.request.post(`${API_URL}/api/dev/token`, { data: { email: user.email, name: user.name } });
    expect(response.ok(), await response.text()).toBe(true);
    const { token } = (await response.json()) as { token: string };
    this.issued.push(token);
    return token;
  }
}

function corsHeaders(request: Request): Record<string, string> {
  const origin = request.headers()["origin"] ?? "http://localhost:8035";
  return {
    "access-control-allow-origin": origin,
    "access-control-allow-credentials": "true",
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "access-control-allow-headers": request.headers()["access-control-request-headers"] ?? "content-type",
    vary: "Origin",
  };
}

function parseBody(request: Request): Record<string, unknown> | null {
  const raw = request.postData();
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as unknown;
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

/** Better Auth's own session token: opaque, and a credential for Neon, never for the API. */
function opaqueToken(user: User): string {
  return `opaque-session-${user.id}`;
}

function userBody(user: User) {
  const now = new Date().toISOString();
  return { id: user.id, email: user.email, name: user.name, emailVerified: true, image: null, createdAt: now, updatedAt: now };
}
