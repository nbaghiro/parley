/* Checks the auth forms run before posting. The API repeats them; these just answer sooner. */

export const MIN_PASSWORD_LENGTH = 8;

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function checkEmail(email: string): string | undefined {
  const value = email.trim();
  if (!value) return "Enter your email address.";
  if (!EMAIL_RE.test(value) || value.length > 320) return "Enter a valid email address, like avery@company.com.";
  return undefined;
}

export function checkPassword(password: string): string | undefined {
  if (!password) return "Enter a password.";
  if (password.length < MIN_PASSWORD_LENGTH) return `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
  return undefined;
}

export function checkName(name: string): string | undefined {
  return name.trim() ? undefined : "Enter your name. It signs the emails Parley drafts for you.";
}

export function checkConfirm(password: string, confirm: string): string | undefined {
  return password === confirm ? undefined : "The two passwords don't match.";
}

export type FieldErrors<K extends string> = Partial<Record<K, string>>;

/** Drop the fields that passed, so `Object.keys(errors).length === 0` means the form is valid. */
export function collect<K extends string>(checks: Record<K, string | undefined>): FieldErrors<K> {
  const out: FieldErrors<K> = {};
  for (const key of Object.keys(checks) as K[]) {
    const message = checks[key];
    if (message) out[key] = message;
  }
  return out;
}
