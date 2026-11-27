import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  THEME_STORAGE_KEY,
  applyTheme,
  readPreference,
  resetThemeStore,
  resolveTheme,
  setThemePreference,
  writePreference,
} from "./theme";

describe("resolveTheme", () => {
  it("keeps an explicit choice regardless of the OS", () => {
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });

  it("follows the OS for system", () => {
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
  });
});

describe("readPreference", () => {
  it("returns a stored preference", () => {
    expect(readPreference({ getItem: () => "dark" })).toBe("dark");
  });

  it("falls back to system for missing, unknown or unreadable values", () => {
    expect(readPreference(undefined)).toBe("system");
    expect(readPreference({ getItem: () => null })).toBe("system");
    expect(readPreference({ getItem: () => "sepia" })).toBe("system");
    expect(
      readPreference({
        getItem: () => {
          throw new Error("blocked");
        },
      }),
    ).toBe("system");
  });
});

describe("writePreference", () => {
  it("stores under the shared key", () => {
    const setItem = vi.fn();
    writePreference({ setItem }, "light");
    expect(setItem).toHaveBeenCalledWith(THEME_STORAGE_KEY, "light");
  });

  it("swallows storage errors", () => {
    expect(() =>
      writePreference(
        {
          setItem: () => {
            throw new Error("quota");
          },
        },
        "dark",
      ),
    ).not.toThrow();
  });
});

describe("setThemePreference", () => {
  beforeEach(() => {
    localStorage.clear();
    resetThemeStore();
    document.documentElement.dataset.theme = "light";
  });

  it("applies and remembers the choice", () => {
    setThemePreference("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
  });

  it("resolves system against the media query", () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query === "(prefers-color-scheme: dark)",
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
    setThemePreference("system");
    expect(document.documentElement.dataset.theme).toBe("dark");
    vi.unstubAllGlobals();
  });
});

describe("applyTheme", () => {
  it("sets data-theme on the element", () => {
    const el = document.createElement("html");
    applyTheme(el, "dark");
    expect(el.dataset.theme).toBe("dark");
  });
});
