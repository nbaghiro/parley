/* Transport and errors for the typed client in client.ts.

   `send` is the fetch the client uses, swappable in tests with `setFetcher`. `ApiError` is what
   every endpoint function throws when a request fails, and `describeError` turns one into copy
   the recruiter can read. */

export class ApiError extends Error {
  readonly status: number;
  /** FastAPI's `detail`: `{code, message}` for errors the API raises on purpose, a list of
      validation errors on 422, or the raw body when something else answered (a proxy). */
  readonly detail: unknown;
  /** Seconds from a Retry-After header, when the API sent one (throttles). */
  readonly retryAfter: number | undefined;

  constructor(status: number, detail: unknown, retryAfter?: number) {
    super(typeof detail === "string" ? detail : `Request failed with ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.retryAfter = retryAfter;
  }
}

export type Fetcher = (request: Request) => Promise<Response>;

let fetcher: Fetcher = (request) => fetch(request);

/** The fetch the typed client calls. */
export function send(request: Request): Promise<Response> {
  return fetcher(request);
}

/** Where the bearer token comes from: the auth client, set by SessionProvider. */
let tokenSource: () => Promise<string | null> = () => Promise.resolve(null);
/** Called when the API answers 401: the session has ended, or there never was one. The handler
    SessionProvider sets acts only while signed in. */
let onUnauthorized: () => void = () => undefined;

export function setTokenSource(source: () => Promise<string | null>): () => void {
  const previous = tokenSource;
  tokenSource = source;
  return () => {
    tokenSource = previous;
  };
}

export function setUnauthorizedHandler(handler: () => void): () => void {
  const previous = onUnauthorized;
  onUnauthorized = handler;
  return () => {
    onUnauthorized = previous;
  };
}

/** `send` with `Authorization: Bearer <jwt>` when the auth client has a token (the dev
    adapter). The production session is the `parley_session` cookie, which the browser adds to
    every same-origin request without help, so a 401 counts whether or not a token went out. */
export async function authorizedSend(request: Request): Promise<Response> {
  const token = await tokenSource().catch(() => null);
  if (token) request.headers.set("Authorization", `Bearer ${token}`);
  const response = await send(request);
  if (response.status === 401) onUnauthorized();
  return response;
}

/** Test hook: swap the transport. Returns a function that restores the previous one. */
export function setFetcher(next: Fetcher): () => void {
  const previous = fetcher;
  fetcher = next;
  return () => {
    fetcher = previous;
  };
}

function parseRetryAfter(value: string | null): number | undefined {
  if (!value) return undefined;
  const seconds = Number(value);
  return Number.isFinite(seconds) && seconds >= 0 ? seconds : undefined;
}

/** What openapi-fetch resolves with. */
type Outcome<T> = { data?: T; error?: unknown; response: Response };

/** Await an openapi-fetch call and return its data, or throw an ApiError. A request that never
    got an answer becomes status 0. */
export async function unwrap<T>(call: Promise<Outcome<T>>): Promise<T> {
  let outcome: Outcome<T>;
  try {
    outcome = await call;
  } catch {
    throw new ApiError(0, "network");
  }
  const { data, error, response } = outcome;
  if (!response.ok) {
    const detail = error && typeof error === "object" && "detail" in error ? (error as { detail: unknown }).detail : error;
    throw new ApiError(response.status, detail, parseRetryAfter(response.headers.get("Retry-After")));
  }
  return data as T;
}

/* ---------- turning errors into interface copy ---------- */

const UNREACHABLE = "Parley's server can't be reached. Check your connection and try again.";

/** The codes the API answers with, mapped to copy that says what happened and what to do. Codes
    not listed here show the API's own message. */
const CODES: Record<string, string> = {
  auth_unavailable: "Sign-in is unavailable right now. Try again in a minute.",
  database_unavailable: "Parley can't reach its database right now. Try again in a minute.",
  gmail_unavailable: "Gmail can't be connected on this server yet. Ask whoever runs Parley to set it up.",
  invite_only: "This address hasn't been invited to Parley yet. Request an invite at /invite and we'll email you when there's a place.",
  email_not_verified: "Confirm your email before signing in. Sign in with a code sent to your address to confirm it.",
  unauthenticated: "Your session has ended. Sign in again.",
};

const TOO_MANY = new Set(["locked", "too_many_requests"]);

function waitPhrase(seconds: number | undefined): string {
  if (seconds === undefined) return "Wait a few minutes, then try again.";
  if (seconds < 60) return "Wait a minute, then try again.";
  const minutes = Math.ceil(seconds / 60);
  return `Wait ${minutes} minute${minutes === 1 ? "" : "s"}, then try again.`;
}

function firstValidationMessage(detail: unknown): string | undefined {
  if (!Array.isArray(detail)) return undefined;
  for (const item of detail) {
    const msg = item && typeof item === "object" ? (item as { msg?: unknown }).msg : undefined;
    if (typeof msg === "string" && msg) {
      const text = msg.replace(/^Value error,\s*/i, "").trim();
      const sentence = text.charAt(0).toUpperCase() + text.slice(1);
      return /[.!?]$/.test(sentence) ? sentence : `${sentence}.`;
    }
  }
  return undefined;
}

function sentence(text: string): string {
  return /[.!?]$/.test(text) ? text : `${text}.`;
}

function structured(error: ApiError): { code?: unknown; message?: unknown } | undefined {
  const raw = error.detail;
  return raw && typeof raw === "object" && !Array.isArray(raw) ? (raw as { code?: unknown; message?: unknown }) : undefined;
}

/** The stable `code` from the API's `{code, message}` detail, when there is one. */
export function errorCode(error: unknown): string | undefined {
  if (!(error instanceof ApiError)) return undefined;
  const code = structured(error)?.code;
  return typeof code === "string" ? code : undefined;
}

function errorMessage(error: ApiError): string | undefined {
  const message = structured(error)?.message;
  return typeof message === "string" && message ? message : undefined;
}

/** The line to show for a failed request. `fallback` covers anything we can't say more about. */
export function describeError(error: unknown, fallback = "Something went wrong. Try again."): string {
  if (!(error instanceof ApiError)) return fallback;
  // A code the API chose says more than the status: a 503 can be the database or Neon's keys,
  // not only a server that isn't there.
  const code = errorCode(error);
  const known = code ? CODES[code] : undefined;
  if (known) return known;
  if (error.status === 0 || (error.status >= 502 && error.status <= 504)) return UNREACHABLE;

  if (error.status === 429) return `Too many attempts. ${waitPhrase(error.retryAfter)}`;
  if (error.status === 422) {
    const message = errorMessage(error);
    return firstValidationMessage(error.detail) ?? (message ? sentence(message) : "Check the highlighted fields and try again.");
  }
  if (code && TOO_MANY.has(code)) return `Too many attempts. ${waitPhrase(error.retryAfter)}`;
  const message = errorMessage(error);
  if (message) return sentence(message);
  return fallback;
}

export function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

/** The API (or its database) is down: no answer, or any 5xx except Neon's key set being
    unreachable, which has its own state (isAuthUnavailable). */
export function isUnreachable(error: unknown): boolean {
  if (!(error instanceof ApiError) || isAuthUnavailable(error)) return false;
  return error.status === 0 || error.status >= 500;
}

/** The API is up but can't check sign-in tokens because Neon Auth's key set can't be fetched. */
export function isAuthUnavailable(error: unknown): boolean {
  return error instanceof ApiError && error.status === 503 && errorCode(error) === "auth_unavailable";
}
