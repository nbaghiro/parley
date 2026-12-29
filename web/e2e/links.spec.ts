import { expect, test } from "@playwright/test";
import { must } from "../src/test/must";

/* Every link on the public site, signed out, on the real stack. Starting from the home page (and
   the hidden videos page), it follows each same-site link it finds and checks that the page opens
   at that address rather than "Page not found" or the sign-in screen, that every #section link
   points at an element that exists, and that mail and outside links are well formed. */

const SEEDS = ["/", "/videos"];

interface Found {
    from: string;
    href: string;
}

test("no public page has a broken link", async ({ page }) => {
    test.setTimeout(120_000);
    const queue = [...SEEDS];
    const visited = new Set<string>();
    const anchors: Found[] = [];
    const external: Found[] = [];
    const mail: Found[] = [];
    const problems: string[] = [];

    while (queue.length) {
        const path = must(queue.shift());
        if (visited.has(path)) continue;
        visited.add(path);

        await page.goto(path);
        await page.waitForLoadState("networkidle");
        const here = new URL(page.url());
        if (here.pathname !== path) problems.push(`${path} redirected to ${here.pathname}`);
        if (await page.getByRole("heading", { name: "Page not found" }).count())
            problems.push(`${path} is not found`);
        if (!(await page.locator("h1").count())) problems.push(`${path} has no h1`);

        const hrefs = await page.$$eval("a[href]", (els) =>
            els.map((a) => a.getAttribute("href") ?? ""),
        );
        for (const href of new Set(hrefs)) {
            if (!href) problems.push(`${path} has an empty link`);
            else if (href.startsWith("mailto:")) mail.push({ from: path, href });
            else if (/^https?:\/\//.test(href) && new URL(href).origin !== here.origin)
                external.push({ from: path, href });
            else {
                const url = new URL(href, here);
                if (url.hash) anchors.push({ from: path, href: url.pathname + url.hash });
                if (!visited.has(url.pathname)) queue.push(url.pathname);
            }
        }
    }

    // Every #section link lands on an element with that id.
    for (const { from, href } of anchors) {
        const [p = "/", id = ""] = href.split("#");
        await page.goto(p);
        if (!(await page.locator(`[id="${decodeURIComponent(id)}"]`).count()))
            problems.push(`${from} links to missing ${href}`);
    }

    for (const { from, href } of mail) {
        if (!/^mailto:[^@\s]+@[^@\s]+$/.test(href))
            problems.push(`${from} has a malformed ${href}`);
    }
    for (const { from, href } of external) {
        if (!href.startsWith("https://")) problems.push(`${from} links to an insecure ${href}`);
    }

    expect(problems, `Pages checked: ${[...visited].join(", ")}`).toEqual([]);
    // The crawl reached the whole site, not just the home page.
    for (const p of [
        "/how-it-works",
        "/pricing",
        "/security",
        "/privacy",
        "/terms",
        "/contact",
        "/signin",
        "/signup",
    ]) {
        expect(visited, `${p} is linked from somewhere`).toContain(p);
    }
});
