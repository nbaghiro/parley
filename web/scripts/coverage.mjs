#!/usr/bin/env node
/* The web coverage gate (.docs/testing.md, "Coverage"): Vitest's coverage (`npm run coverage`,
   coverage/coverage-final.json) with what the end-to-end specs ran in Chromium added to it,
   failing below the floors.

   e2e/helpers.ts saves, for each test, Chromium's counts for every module under /src and the
   module as Vite's dev server served it (scripts/e2e.sh, E2E_COVERAGE). Here the counts for one
   module are summed across tests and mapped through its inline source map to the file under src/,
   with the converter Vitest's v8 provider uses. Vitest's map, which lists every file under src/
   whether a test loaded it or not, decides what counts: a browser hit adds to a statement, function
   or branch that starts where one of Vitest's does, and anything only the browser saw (Vite's
   import rewriting, for one) is left out, so the browser can't add to the totals.

   Usage: node scripts/coverage.mjs [browser coverage directory, by default ../.e2e/cov/web]. */

import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createCoverageMap } from "@vitest/istanbul-lib-coverage";
import { convert } from "ast-v8-to-istanbul";
import { parse } from "vite";

/** @type {Record<"statements" | "branches" | "functions" | "lines", number>} */
const FLOORS = { statements: 85, branches: 80, functions: 80, lines: 89 };
/** @type {(keyof typeof FLOORS)[]} */
const METRICS = ["statements", "branches", "functions", "lines"];

const web = fileURLToPath(new URL("..", import.meta.url));
const unitPath = join(web, "coverage", "coverage-final.json");
const browserDir = process.argv[2] ?? join(web, "..", ".e2e", "cov", "web");

/** @param {string} message @returns {never} */
function fail(message) {
    console.error(message);
    process.exit(1);
}

/** @typedef {import("node:inspector").Profiler.FunctionCoverage} FunctionCoverage */
/** @typedef {{ url: string, hash: string, functions: FunctionCoverage[] }} Saved */
/** @typedef {import("@vitest/istanbul-lib-coverage").CoverageMapData} CoverageMapData */
/** @typedef {import("@vitest/istanbul-lib-coverage").Range} Range */

/** @param {unknown} value @returns {value is Saved[]} */
function isSaved(value) {
    return (
        Array.isArray(value) &&
        value.every(
            (entry) =>
                typeof Reflect.get(entry, "url") === "string" &&
                typeof Reflect.get(entry, "hash") === "string" &&
                Array.isArray(Reflect.get(entry, "functions")),
        )
    );
}

/** @param {unknown} value @returns {value is CoverageMapData} */
function isCoverageData(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** @param {string} path @returns {unknown} */
function readJson(path) {
    return JSON.parse(readFileSync(path, "utf8"));
}

if (!existsSync(unitPath)) fail(`${unitPath} is missing: run npm run coverage first.`);
const unitData = readJson(unitPath);
if (!isCoverageData(unitData)) fail(`${unitPath} isn't a coverage map.`);
const runs = existsSync(browserDir)
    ? readdirSync(browserDir).filter((name) => name.endsWith(".json"))
    : [];
if (runs.length === 0)
    fail(`No browser coverage in ${browserDir}: run the e2e suite with E2E_COVERAGE=web first.`);

/** Adds a test's counts for a script, offset by offset, read as the converter reads them: the
    innermost range holding an offset gives its count, and an offset no range holds never ran.
    @param {FunctionCoverage[]} functions @param {Float64Array} into */
function addCounts(functions, into) {
    const ranges = functions
        .flatMap((fn) => fn.ranges)
        .sort((a, b) => b.endOffset - b.startOffset - (a.endOffset - a.startOffset));
    const end = Math.min(into.length, Math.max(0, ...ranges.map((range) => range.endOffset)));
    const counts = new Float64Array(end);
    for (const range of ranges) counts.fill(range.count, range.startOffset, range.endOffset);
    for (let i = 0; i < end; i++) into[i] = (into[i] ?? 0) + (counts[i] ?? 0);
}

/** Summed counts as one flat list of ranges, which the converter reads back unchanged.
    @param {Float64Array} counts @returns {FunctionCoverage[]} */
function asRanges(counts) {
    /** @type {FunctionCoverage["ranges"]} */
    const ranges = [];
    let start = 0;
    for (let i = 1; i <= counts.length; i++) {
        if (i < counts.length && counts[i] === counts[start]) continue;
        ranges.push({ startOffset: start, endOffset: i, count: counts[start] ?? 0 });
        start = i;
    }
    return [{ functionName: "", isBlockCoverage: true, ranges }];
}

/** @type {Map<string, { url: string, counts: Float64Array }>} */
const modules = new Map();
for (const name of runs) {
    const saved = readJson(join(browserDir, name));
    if (!isSaved(saved)) fail(`${join(browserDir, name)} isn't saved browser coverage.`);
    for (const { url, hash, functions } of saved) {
        let module = modules.get(hash);
        if (!module) {
            const length = readFileSync(join(browserDir, "sources", `${hash}.js`), "utf8").length;
            module = { url, counts: new Float64Array(length) };
            modules.set(hash, module);
        }
        addCounts(functions, module.counts);
    }
}

const browser = createCoverageMap({});
for (const [hash, { url, counts }] of modules) {
    const code = readFileSync(join(browserDir, "sources", `${hash}.js`), "utf8");
    const { program, errors } = await parse(`${hash}.js`, code, {
        lang: "js",
        sourceType: "module",
    });
    if (errors.length > 0) fail(`${url} as served doesn't parse: ${errors[0]?.message ?? ""}`);
    browser.merge(
        await convert({
            code,
            ast: program,
            coverage: { url: pathToFileURL(join(web, url)).href, functions: asRanges(counts) },
        }),
    );
}

/** @param {Range} range */
const startOf = (range) => `${String(range.start.line)}:${String(range.start.column)}`;

/** Ids by where each item starts.
    @template T @param {Record<string, T>} items @param {(item: T) => Range} rangeOf */
function byStart(items, rangeOf) {
    /** @type {Map<string, string[]>} */
    const ids = new Map();
    for (const [id, item] of Object.entries(items)) {
        const key = startOf(rangeOf(item));
        ids.set(key, [...(ids.get(key) ?? []), id]);
    }
    return ids;
}

/** Calls `pair` with each browser id and the unit id that starts at the same place; items that
    start at the same place pair up in order.
    @template T @param {Record<string, T>} unitItems @param {Record<string, T>} browserItems
    @param {(item: T) => Range} rangeOf @param {(unitId: string, browserId: string) => void} pair */
function pairUp(unitItems, browserItems, rangeOf, pair) {
    const unitIds = byStart(unitItems, rangeOf);
    for (const [key, browserIds] of byStart(browserItems, rangeOf)) {
        const matching = unitIds.get(key) ?? [];
        browserIds.forEach((browserId, i) => {
            const unitId = matching[i];
            if (unitId !== undefined) pair(unitId, browserId);
        });
    }
}

const unitOnly = createCoverageMap(unitData).getCoverageSummary();
const merged = createCoverageMap(unitData);
const browserFiles = new Set(browser.files());
for (const file of merged.files()) {
    if (!browserFiles.has(file)) continue;
    const into = merged.fileCoverageFor(file).data;
    const seen = browser.fileCoverageFor(file).data;
    pairUp(
        into.statementMap,
        seen.statementMap,
        (range) => range,
        (unitId, browserId) => {
            into.s[unitId] = (into.s[unitId] ?? 0) + (seen.s[browserId] ?? 0);
        },
    );
    pairUp(
        into.fnMap,
        seen.fnMap,
        (fn) => fn.loc,
        (unitId, browserId) => {
            into.f[unitId] = (into.f[unitId] ?? 0) + (seen.f[browserId] ?? 0);
        },
    );
    pairUp(
        into.branchMap,
        seen.branchMap,
        (branch) => branch.loc,
        (unitId, browserId) => {
            const unitHits = into.b[unitId] ?? [];
            const browserHits = seen.b[browserId] ?? [];
            if (unitHits.length === browserHits.length)
                into.b[unitId] = unitHits.map((hits, i) => hits + (browserHits[i] ?? 0));
        },
    );
}

const total = merged.getCoverageSummary();
console.log(`Web coverage, Vitest with ${String(runs.length)} e2e tests in Chromium:`);
const failures = [];
/** @param {{ covered: number, total: number }} totals */
const percent = ({ covered, total }) => (total === 0 ? 100 : (100 * covered) / total);
for (const metric of METRICS) {
    const pct = percent(total[metric]);
    console.log(
        `  ${metric.padEnd(10)} ${pct.toFixed(2).padStart(6)}% (${String(total[metric].covered)}/${String(total[metric].total)}), Vitest alone ${percent(unitOnly[metric]).toFixed(2)}%, floor ${String(FLOORS[metric])}%`,
    );
    if (pct < FLOORS[metric])
        failures.push(
            `${metric} ${pct.toFixed(2)}% is below the floor of ${String(FLOORS[metric])}%`,
        );
}
if (failures.length > 0) fail(`\n${failures.join("\n")}`);
