import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { GmailReturn } from "./GmailReturn";

afterEach(() => {
    cleanup();
    window.history.replaceState(null, "", "/");
});

describe("GmailReturn", () => {
    it("shows a refusal as an alert, and leaves Settings to say it itself", () => {
        window.history.replaceState(null, "", "/searches/s1?gmail=failed");
        render(<GmailReturn skip={false} />);
        expect(screen.getByRole("alert").textContent).toBe(
            "Gmail couldn't be connected. Try again in a minute.",
        );
        cleanup();
        window.history.replaceState(null, "", "/settings?gmail=connected");
        render(<GmailReturn skip />);
        expect(screen.queryByRole("status")).toBeNull();
        expect(window.location.search).toBe("?gmail=connected");
    });
});
