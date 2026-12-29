/* Checks the auth forms run before calling the auth service. The service repeats them; these
   just answer sooner. */

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Neon Auth's one-time codes are six digits. */
export const CODE_LENGTH = 6;

/** Seconds before another code can be requested for the same address. */
const RESEND_COOLDOWN_S = 30;

export function checkEmail(email: string): string | undefined {
    const value = email.trim();
    if (!value) return "Enter your email address.";
    if (!EMAIL_RE.test(value) || value.length > 320)
        return "Enter a valid email address, like avery@company.com.";
    return undefined;
}

export function checkName(name: string): string | undefined {
    return name.trim() ? undefined : "Enter your name. It signs the emails Parley drafts for you.";
}

/** The API's bounds for a new password (api/app/routes/auth.py). */
export const PASSWORD_MIN = 8;
const PASSWORD_MAX = 200;

/** The password on the sign-in form. Only its presence is checked here: an older password
    shorter than today's minimum still signs in. */
export function checkPassword(password: string): string | undefined {
    return password ? undefined : "Enter your password.";
}

/** A password being chosen, at sign-up or reset. Spaces count, as they do for the API. */
export function checkNewPassword(password: string): string | undefined {
    if (!password) return "Choose a password.";
    if (password.length < PASSWORD_MIN) return `Use at least ${String(PASSWORD_MIN)} characters.`;
    if (password.length > PASSWORD_MAX) return `Use ${String(PASSWORD_MAX)} characters or fewer.`;
    return undefined;
}

/** Digits only: pasted codes often arrive with spaces or a dash in the middle. */
export function cleanCode(code: string): string {
    return code.replace(/\D/g, "").slice(0, CODE_LENGTH);
}

export function checkCode(code: string): string | undefined {
    const digits = cleanCode(code);
    if (!digits) return "Enter the code from the email.";
    if (digits.length !== CODE_LENGTH) return `The code has ${String(CODE_LENGTH)} digits.`;
    return undefined;
}

/** Whole seconds until another code can be sent, 0 when it can be sent now. */
export function cooldownLeft(
    sentAt: number | null,
    now: number,
    cooldown = RESEND_COOLDOWN_S,
): number {
    if (sentAt === null) return 0;
    return Math.max(0, Math.ceil((sentAt + cooldown * 1000 - now) / 1000));
}

export type FieldErrors<K extends string> = Partial<Record<K, string>>;

/** Drop the fields that passed, so `Object.keys(errors).length === 0` means the form is valid. */
export function collect<K extends string>(checks: Record<K, string | undefined>): FieldErrors<K> {
    const out: FieldErrors<K> = {};
    for (const key in checks) {
        const message = checks[key];
        if (message) out[key] = message;
    }
    return out;
}
