#!/usr/bin/env node
/* Keeps the end-to-end specs on the real stack (plan section 12). `route.fulfill` may only
   inject a failure (a 4xx or 5xx), stub a third-party page such as linkedin.com (HTML), or edit a
   real answer it fetched first (`{ response, ... }`). A 2xx JSON body made up in a spec would be
   product data the API never returned, so it fails `npm run lint`.

   A deliberate exception carries `e2e-mocks: allow` and the reason in a comment on one of the
   three lines above the call.

   The app suite's specs take `test` and `expect` from e2e/helpers.ts, whose fixture records the
   web app's coverage in Chromium, so a spec that imports them from @playwright/test fails too. */

import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const e2e = join(root, "e2e");
const ALLOW = "e2e-mocks: allow";

/** @param {string} dir @returns {string[]} */
function files(dir) {
    return readdirSync(dir).flatMap((name) => {
        const path = join(dir, name);
        if (statSync(path).isDirectory()) return files(path);
        return name.endsWith(".ts") ? [path] : [];
    });
}

/** The text between the parentheses of the call that opens at `start` (the "(" index).
    @param {string} source @param {number} start @returns {string} */
function argumentsAt(source, start) {
    let depth = 0;
    for (let i = start; i < source.length; i++) {
        const ch = source[i];
        if (ch === "(") depth++;
        else if (ch === ")" && --depth === 0) return source.slice(start + 1, i);
    }
    return source.slice(start + 1);
}

/** @type {string[]} */
const problems = [];
for (const path of files(e2e)) {
    const source = readFileSync(path, "utf8");
    const lines = source.split("\n");
    const name = relative(root, path).split(sep).join("/");
    const ownSuite = !/^e2e\/(live|hosted)\//.test(name) && name !== "e2e/helpers.ts";
    if (
        ownSuite &&
        /^import \{[^}]*\b(?<!type )(test|expect)\b[^}]*\} from "@playwright\/test"/m.test(source)
    )
        problems.push(`${name}: takes test or expect from @playwright/test, not from ./helpers`);
    for (const match of source.matchAll(/\bfulfill\(/g)) {
        const args = argumentsAt(source, match.index + match[0].length - 1);
        if (/(^|[{,\s])response\s*[,}]/.test(args)) continue;
        const status = Number(/status:\s*(\d{3})/.exec(args)?.[1] ?? 200);
        const json = /\bjson:/.test(args) || args.includes("application/json");
        if (status < 200 || status >= 300 || !json) continue;
        const line = source.slice(0, match.index).split("\n").length;
        const above = lines.slice(Math.max(0, line - 4), line).join("\n");
        if (above.includes(ALLOW)) continue;
        problems.push(
            `${name}:${String(line)}: route.fulfill answers ${String(status)} with a JSON body made up in the spec`,
        );
    }
}

if (problems.length > 0) {
    console.error(problems.join("\n"));
    console.error(
        `\nUse the real API, or inject a failure. A deliberate exception needs a comment with "${ALLOW}" and the reason on a line just above.`,
    );
    process.exit(1);
}
