import { describe, expect, it } from "vitest";

import { isPlainKey, isTypingTarget, shouldSubmit } from "./keys";

const key = (k: string, extra: KeyboardEventInit = {}) =>
    new KeyboardEvent("keydown", { key: k, ...extra });

describe("keys", () => {
    it("isTypingTarget spots fields", () => {
        const input = document.createElement("input");
        const area = document.createElement("textarea");
        const div = document.createElement("div");
        const editable = document.createElement("div");
        editable.setAttribute("contenteditable", "true");
        const child = document.createElement("span");
        editable.appendChild(child);
        document.body.append(input, area, div, editable);
        expect(isTypingTarget(input)).toBe(true);
        expect(isTypingTarget(area)).toBe(true);
        expect(isTypingTarget(child)).toBe(true);
        expect(isTypingTarget(div)).toBe(false);
        expect(isTypingTarget(null)).toBe(false);
        document.body.replaceChildren();
    });

    it("isPlainKey ignores modifiers", () => {
        expect(isPlainKey(key("n"), "n")).toBe(true);
        expect(isPlainKey(key("N"), "n")).toBe(true);
        expect(isPlainKey(key("n", { metaKey: true }), "n")).toBe(false);
        expect(isPlainKey(key("n", { shiftKey: true }), "n")).toBe(false);
        expect(isPlainKey(key("m"), "n")).toBe(false);
    });

    it("shouldSubmit on Enter only", () => {
        expect(shouldSubmit(key("Enter"))).toBe(true);
        expect(shouldSubmit(key("Enter", { shiftKey: true }))).toBe(false);
        expect(shouldSubmit(key("Enter", { isComposing: true }))).toBe(false);
        expect(shouldSubmit(key("a"))).toBe(false);
    });
});
