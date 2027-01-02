import { describe, expect, it } from "vitest";

import { sparkPoints } from "./spark";

describe("sparkPoints", () => {
    it("scales to the largest value inside 2px of padding", () => {
        expect(sparkPoints([0, 5, 10], 20, 22)).toBe("0.0,20.0 10.0,11.0 20.0,2.0");
    });

    it("handles empty, single and all-zero series", () => {
        expect(sparkPoints([], 20, 22)).toBe("");
        expect(sparkPoints([3], 20, 22)).toBe("0.0,2.0");
        expect(sparkPoints([0, 0], 20, 22)).toBe("0.0,20.0 20.0,20.0");
    });
});
