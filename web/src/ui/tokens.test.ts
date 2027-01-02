// @vitest-environment node
import { describe, expect, it } from "vitest";

import { readFileSync } from "node:fs";
import { must } from "@/test/helpers";

const css = readFileSync(new URL("./tokens.css", import.meta.url), "utf8");

/* Plan section 3.1, light and dark. A change to a token should be a change to the plan too. */
const PLAN: Record<string, [light: string, dark: string]> = {
    "--bg": ["#ffffff", "#131416"],
    "--side": ["#f8f8f7", "#0f1012"],
    "--card": ["#ffffff", "#1b1c1f"],
    "--soft": ["#f5f5f4", "#202125"],
    "--soft2": ["#ececea", "#2a2b30"],
    "--ink": ["#1b1b1a", "#ececee"],
    "--mute": ["#6b6b68", "#a1a3a9"],
    "--faint": ["#9a9a96", "#6f7178"],
    "--line": ["#e9e9e6", "#26272b"],
    "--line2": ["#dededa", "#34353b"],
    "--pri": ["#1b1b1a", "#ececee"],
    "--pri-ink": ["#ffffff", "#131416"],
    "--acc": ["#4a5d78", "#a3b3cb"],
    "--acc-soft": ["#eef1f5", "#222934"],
    "--hl": ["#fbf3dc", "#3a321c"],
    "--hl-line": ["#efdfae", "#5a4b22"],
    "--hl-ink": ["#6b4f00", "#f1d88f"],
    "--good": ["#2d7a4f", "#6fcf97"],
    "--warn": ["#a5660a", "#e9b45c"],
    "--bad": ["#b64330", "#f08a75"],
};

function block(selector: string): Record<string, string> {
    const start = css.indexOf(selector);
    expect(start, `${selector} block`).toBeGreaterThanOrEqual(0);
    const body = css.slice(css.indexOf("{", start) + 1, css.indexOf("}", start));
    return Object.fromEntries(
        [...body.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [must(m[1]), must(m[2]).trim()]),
    );
}

describe("tokens.css", () => {
    const light = block('[data-theme="light"]');
    const dark = block('[data-theme="dark"]');

    it.each(Object.entries(PLAN))("%s matches the plan", (name, [l, d]) => {
        expect(light[name]).toBe(l);
        expect(dark[name]).toBe(d);
    });
});
