import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { GmailReturn } from "./GmailReturn";

afterEach(() => {
    cleanup();
    window.history.replaceState(null, "", "/");
});

describe("GmailReturn", () => {
    it("says Gmail is connected once, drops ?gmail= from the URL, and can be dismissed", async () => {
        window.history.replaceState(null, "", "/searches/s1?gmail=connected&candidate=c1");
        render(<GmailReturn skip={false} />);
        expect(screen.getByRole("status").textContent).toMatch(/^Gmail is connected\./);
        await waitFor(() => {
            expect(window.location.search).toBe("?candidate=c1");
        });
        expect(screen.getByRole("status")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
        expect(screen.queryByRole("status")).toBeNull();
    });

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
