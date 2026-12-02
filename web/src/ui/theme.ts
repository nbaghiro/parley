/* Theme preference: the recruiter picks light, dark or system; system follows the OS. With no
   choice made the app is light, like the public site and sign-in, so arriving from them doesn't
   switch themes.
   The resolved theme is written to <html data-theme>, which the tokens in tokens.css key on.
   index.html runs the same resolution inline before first paint. */

import { useCallback, useEffect, useSyncExternalStore } from "react";

export type Theme = "light" | "dark";
export type ThemePreference = Theme | "system";

export const THEME_STORAGE_KEY = "parley.theme";
export const THEME_PREFERENCES: readonly ThemePreference[] = ["light", "dark", "system"];
const DARK_QUERY = "(prefers-color-scheme: dark)";

export function isThemePreference(value: unknown): value is ThemePreference {
  return value === "light" || value === "dark" || value === "system";
}

export function resolveTheme(preference: ThemePreference, systemPrefersDark: boolean): Theme {
  if (preference === "system") return systemPrefersDark ? "dark" : "light";
  return preference;
}

/** The theme before the recruiter picks one, matching the public site. */
export const DEFAULT_PREFERENCE: ThemePreference = "light";

/** Storage can be missing or throw (private windows, blocked site data); fall back to the default. */
export function readPreference(storage: Pick<Storage, "getItem"> | undefined): ThemePreference {
  try {
    const stored = storage?.getItem(THEME_STORAGE_KEY);
    return isThemePreference(stored) ? stored : DEFAULT_PREFERENCE;
  } catch {
    return DEFAULT_PREFERENCE;
  }
}

export function writePreference(
  storage: Pick<Storage, "setItem"> | undefined,
  preference: ThemePreference,
): void {
  try {
    storage?.setItem(THEME_STORAGE_KEY, preference);
  } catch {
    // The choice still applies for this page; it just won't be remembered.
  }
}

export function applyTheme(root: HTMLElement, theme: Theme): void {
  root.dataset.theme = theme;
}

function safeStorage(): Storage | undefined {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
}

function systemPrefersDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(DARK_QUERY).matches;
}

/* A tiny store so every component using the hook sees the same preference. */
const listeners = new Set<() => void>();
let current: ThemePreference | undefined;

function getPreference(): ThemePreference {
  current ??= readPreference(safeStorage());
  return current;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setThemePreference(preference: ThemePreference): void {
  current = preference;
  writePreference(safeStorage(), preference);
  applyTheme(document.documentElement, resolveTheme(preference, systemPrefersDark()));
  listeners.forEach((listener) => listener());
}

/** Test hook: forget the cached preference so the next read goes back to storage. */
export function resetThemeStore(): void {
  current = undefined;
}

export function useTheme(): {
  preference: ThemePreference;
  theme: Theme;
  setPreference: (preference: ThemePreference) => void;
} {
  const preference = useSyncExternalStore(subscribe, getPreference, () => DEFAULT_PREFERENCE);
  const dark = useSyncExternalStore(
    (onChange) => {
      if (typeof window.matchMedia !== "function") return () => {};
      const query = window.matchMedia(DARK_QUERY);
      query.addEventListener("change", onChange);
      return () => query.removeEventListener("change", onChange);
    },
    systemPrefersDark,
    () => false,
  );
  const theme = resolveTheme(preference, dark);

  useEffect(() => {
    applyTheme(document.documentElement, theme);
  }, [theme]);

  const setPreference = useCallback((next: ThemePreference) => setThemePreference(next), []);
  return { preference, theme, setPreference };
}
