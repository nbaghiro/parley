/* Per-browser conveniences (a collapsed sidebar). Storage can be missing or throw in private
   windows, so every read and write is guarded and falls back to the default. */

function storage(): Storage | undefined {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
}

export function readFlag(key: string, fallback = false): boolean {
  try {
    const value = storage()?.getItem(key);
    return value === "1" ? true : value === "0" ? false : fallback;
  } catch {
    return fallback;
  }
}

export function writeFlag(key: string, value: boolean): void {
  try {
    storage()?.setItem(key, value ? "1" : "0");
  } catch {
    // Not remembered, but the change still applies on this page.
  }
}
