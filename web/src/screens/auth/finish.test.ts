import { describe, expect, it } from "vitest";

import { landingFor } from "./finish";

const s = (id: string, status: "draft" | "running" | "paused" | "closed", needs = 0) => ({
    id,
    title: id,
    status,
    needs,
    status_line: "",
});

describe("landingFor", () => {
    it("opens Today with no searches or several", () => {
        expect(landingFor([])).toBe("/");
        expect(landingFor([s("a", "running", 3), s("b", "draft")])).toBe("/");
    });

    it("opens the only search while it's a draft or just started", () => {
        expect(landingFor([s("a/b", "draft")])).toBe("/searches/a%2Fb");
        expect(landingFor([s("a", "running")])).toBe("/searches/a");
    });

    it("opens Today when the only search is paused or closed", () => {
        expect(landingFor([s("a", "paused")])).toBe("/");
        expect(landingFor([s("a", "closed")])).toBe("/");
    });
});
