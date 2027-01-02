/* Signing in through the API's routes (/api/auth/*, .docs/neon-auth-plan.md section 4). The API
   talks to Neon Auth and keeps the session in the `parley_session` cookie, which is HttpOnly and
   on this site's own origin, so the browser holds no token: every request to /api carries the
   cookie on its own, and there is nothing here to refresh.

   Each call goes through `publicApi` (lib/api/client.ts), which sends without `authorizedSend`,
   so a refused password never reads as a session that ended. The API answers
   a refusal with a problem response, `{detail: {code, message}}`, and `describeAuthError` turns
   its code into the line the form shows. The routes never say whether an address has an
   account: a wrong password and an unknown address get the same answer, and asking for a code
   always succeeds. */

import { publicApi } from "@/lib/api/client";
import { ApiError, describeError, errorCode, send, unwrap } from "@/lib/api/http";
import { offeredZone } from "@/lib/rules";

import { AuthFailure, type NeonAuthClient, type SignInNext } from "./types";

/** The API's codes for a refused sign-in, and what the form says for each. Codes not listed
    here (auth_unavailable, a rate limit, a field the API rejected) fall back to describeError. */
const CODES: Record<string, string> = {
    wrong_password: "That email and password don't match.",
    wrong_code: "That code isn't right. Check the email and try again, or send a new code.",
    code_expired: "That code has expired. Send a new one.",
    too_many_attempts: "Too many wrong codes. Send a new one and try again.",
    weak_password: "That password isn't accepted. Please choose a different one.",
    rate_limited: "Too many attempts. Wait a few minutes, then try again.",
    bad_origin: "This page couldn't reach sign-in. Reload it and try again.",
};

/** The line to show for a failed auth call. */
export function describeAuthError(error: unknown, fallback: string): string {
    if (error instanceof AuthFailure) return error.message;
    const code = errorCode(error);
    const known = code ? CODES[code] : undefined;
    return known ?? describeError(error, fallback);
}

/** Run a call and turn any failure into an AuthFailure carrying the copy and the API's code. */
async function call<T>(
    run: () => Promise<{ data?: T; error?: unknown; response: Response }>,
    fallback: string,
): Promise<T> {
    try {
        return await unwrap(run());
    } catch (error) {
        const code =
            error instanceof ApiError
                ? (errorCode(error) ?? (error.status === 0 ? "network" : undefined))
                : undefined;
        throw new AuthFailure(describeAuthError(error, fallback), code);
    }
}

const SIGN_IN_FAILED = "Signing in didn't work. Try again.";
const CODE_FAILED = "The code couldn't be sent. Try again.";

export function createNeonAuth(): NeonAuthClient {
    return {
        kind: "neon",
        getToken: () => Promise.resolve(null),
        async hasSession() {
            // Throws the ApiError, so SessionProvider can tell an outage from being signed out.
            const { user } = await unwrap(publicApi.GET("/api/auth/session"));
            return user !== null;
        },
        async signOut() {
            try {
                await send(
                    new Request(new URL("/api/auth/sign-out", window.location.origin), {
                        method: "POST",
                    }),
                );
            } catch {
                // The API clears the cookie when it hears from the browser; until then nothing else
                // can use it, and the page forgets the recruiter either way.
            }
        },
        async signUp(body) {
            const { next } = await call(
                () => publicApi.POST("/api/auth/sign-up", { body }),
                "Your account couldn't be created. Try again.",
            );
            return next;
        },
        async verifyEmail(body) {
            await call(() => publicApi.POST("/api/auth/verify", { body }), SIGN_IN_FAILED);
        },
        async signIn(body): Promise<SignInNext> {
            const { next } = await call(
                () => publicApi.POST("/api/auth/sign-in", { body }),
                SIGN_IN_FAILED,
            );
            return next;
        },
        async sendCode(email) {
            await call(() => publicApi.POST("/api/auth/code", { body: { email } }), CODE_FAILED);
        },
        async signInWithCode(body) {
            await call(() => publicApi.POST("/api/auth/code/sign-in", { body }), SIGN_IN_FAILED);
        },
        async requestReset(email) {
            await call(() => publicApi.POST("/api/auth/reset", { body: { email } }), CODE_FAILED);
        },
        async resetPassword(body): Promise<SignInNext> {
            const { next } = await call(
                () => publicApi.POST("/api/auth/reset", { body }),
                "Your password couldn't be changed. Try again.",
            );
            // `code` only answers a request without one, which this never sends.
            return next === "verify" ? "verify" : "signed-in";
        },
        google(returnTo) {
            // A full page load: the API sends the browser on to Google by way of Neon, and its
            // callback comes back to `returnTo`, or to /signin?error=... when it can't. `origin`
            // brings Google back to this origin when the API allows it, where the cookies are.
            // `zone` is the browser's time zone, for an account Google creates.
            const query = new URLSearchParams({ return: returnTo, origin: window.location.origin });
            const zone = offeredZone();
            if (zone) query.set("zone", zone);
            window.location.assign(`/api/auth/google?${query.toString()}`);
            return Promise.resolve();
        },
    };
}
