import { fireEvent, render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { must } from "@/test/helpers";

import { Avatar } from "./Avatar";

describe("Avatar", () => {
    it("shows initials without a photo", () => {
        const { container } = render(<Avatar name="Sam Patel" />);
        expect(container.textContent).toBe("SP");
        expect(container.querySelector("img")).toBeNull();
    });

    it("shows the photo, and the initials if it fails to load", () => {
        const { container } = render(<Avatar name="Sam Patel" src="/avatars/active.jpg" />);
        const img = container.querySelector("img");
        expect(img?.getAttribute("src")).toBe("/avatars/active.jpg");
        fireEvent.error(must(img));
        expect(container.querySelector("img")).toBeNull();
        expect(container.textContent).toBe("SP");
    });
});
