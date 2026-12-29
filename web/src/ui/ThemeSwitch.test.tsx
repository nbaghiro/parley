import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { resetThemeStore } from "./theme";
import { ThemeSwitch } from "./ThemeSwitch";

describe("ThemeSwitch", () => {
    beforeEach(() => {
        localStorage.clear();
        resetThemeStore();
    });
    afterEach(cleanup);

    it("starts on light and switches the document theme", () => {
        render(<ThemeSwitch />);
        expect(screen.getByRole("button", { name: "Light" }).getAttribute("aria-pressed")).toBe(
            "true",
        );

        fireEvent.click(screen.getByRole("button", { name: "Dark" }));
        expect(document.documentElement.dataset.theme).toBe("dark");
        expect(screen.getByRole("button", { name: "Dark" }).getAttribute("aria-pressed")).toBe(
            "true",
        );

        fireEvent.click(screen.getByRole("button", { name: "Light" }));
        expect(document.documentElement.dataset.theme).toBe("light");
    });
});
