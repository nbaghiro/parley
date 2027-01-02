import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FitScore } from "./FitScore";

describe("FitScore", () => {
    it.each([
        [93.6, "Fit 94 of 100"],
        [-4, "Fit 0 of 100"],
        [140, "Fit 100 of 100"],
        [Number.NaN, "Fit 0 of 100"],
    ])("rounds and clamps %s so the bar and the label agree", (score, label) => {
        render(<FitScore score={score} />);
        expect(screen.getByLabelText(label).textContent).toBe(label.split(" ")[1]);
    });

    it("says Not scored before there's a score", () => {
        render(<FitScore score={null} />);
        expect(screen.getByText("Not scored")).toBeTruthy();
    });
});
