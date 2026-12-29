/** An unsigned JWT with the given claims, for tests that only read the payload. */
export function jwt(claims: Record<string, unknown>): string {
    const b64 = (value: unknown) =>
        btoa(JSON.stringify(value)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    return `${b64({ alg: "EdDSA" })}.${b64(claims)}.sig`;
}
