/** The value, or an error naming what's missing: narrows a lookup the test depends on. */
export function must<T>(value: T | null | undefined, what = "a value the test depends on"): T {
    if (value === null || value === undefined) throw new Error(`missing ${what}`);
    return value;
}
