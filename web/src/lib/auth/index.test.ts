import { describe, expect, it } from "vitest";

import { createAuth, providerFromEnv } from "./index";

describe("providerFromEnv", () => {
  it("picks the dev adapter only when asked, and the API's sign-in otherwise", () => {
    expect(providerFromEnv("dev")).toBe("dev");
    expect(providerFromEnv(" DEV ")).toBe("dev");
    expect(providerFromEnv(undefined)).toBe("neon");
    expect(providerFromEnv("neon")).toBe("neon");
    // The old stand-in build is gone; anything unknown gets the production screens.
    expect(providerFromEnv("fake-neon")).toBe("neon");
  });
});

describe("createAuth", () => {
  it("builds the client for each kind", () => {
    expect(createAuth("neon").kind).toBe("neon");
    expect(createAuth("dev").kind).toBe("dev");
  });
});
