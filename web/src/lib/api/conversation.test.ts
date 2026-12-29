import { afterEach, describe, expect, it } from "vitest";

import { PLAN_BRIEF, fixturePlan, fixtureRules } from "@/test/cards";
import { fakeApi } from "@/test/fakeApi";

import {
    act,
    cardKey,
    createSearch,
    getCards,
    closeSearch,
    getSearch,
    listTurns,
    pauseSearch,
    resumeSearch,
    setSearchRules,
    startSearch,
    uploadFile,
    uploadProblem,
    UPLOAD_MAX_BYTES,
    type Search,
    type Turn,
} from "./conversation";
import { ApiError } from "./http";

let restore: (() => void) | undefined;
afterEach(() => {
    restore?.();
});

describe("cards", () => {
    it("keys a card by its type and ref", () => {
        expect(cardKey("plan", "search:s1")).toBe("plan:search:s1");
    });

    it("asks for cards by key and acts by key", async () => {
        const api = fakeApi({
            "GET /api/cards": (_body, url) => ({
                body: url.searchParams.getAll("ref").map((key) => ({ ...fixturePlan("s1"), key })),
            }),
            "POST /api/act": (body) => ({
                body: { ...fixturePlan("s1", { status: "running" }), key: body.ref },
            }),
        });
        restore = api.restore;
        expect(await getCards([])).toEqual([]);
        const cards = await getCards(["plan:search:s1", "file:file:k1"]);
        expect(cards.map((c) => c.key)).toEqual(["plan:search:s1", "file:file:k1"]);
        const card = await act("start", "plan:search:s1");
        expect(card).toMatchObject({ type: "plan", status: "running" });
        expect(api.calls.at(-1)).toMatchObject({
            method: "POST",
            path: "/api/act",
            body: { verb: "start", ref: "plan:search:s1", args: {} },
        });
    });

    it("throws the API's refusal from an action", async () => {
        restore = fakeApi({
            "POST /api/act": {
                status: 409,
                body: {
                    detail: {
                        code: "action_refused",
                        message: "Before starting: Add the job title.",
                    },
                },
            },
        }).restore;
        const error: unknown = await act("start", "plan:search:s1").catch((e: unknown) => e);
        expect(error).toBeInstanceOf(ApiError);
        expect(error).toMatchObject({
            status: 409,
            detail: { code: "action_refused", message: "Before starting: Add the job title." },
        });
    });
});

describe("turns and searches", () => {
    const turn = (id: string): Turn => ({
        id,
        search_id: "s1",
        speaker: "parley",
        kind: "update",
        body: "Found 6 people.",
        cards: [],
        attachments: [],
        created_at: "2026-11-28T10:00:00Z",
    });

    it("reads a thread page with the cursor", async () => {
        let query = "";
        const api = fakeApi({
            "GET /api/turns": (_b, url) => {
                query = url.search;
                return { body: { turns: [turn("t1")], before: "t1" } };
            },
        });
        restore = api.restore;
        const page = await listTurns("s1", "t9");
        expect(api.calls[0]?.path).toBe("/api/turns");
        expect(query).toBe("?search=s1&before=t9");
        expect(page).toMatchObject({ turns: [{ id: "t1", kind: "update" }], before: "t1" });
        await listTurns(null, "t3");
        expect(query).toBe("?today=true&before=t3");
    });

    it("creates and reads a search, and runs its actions", async () => {
        const search: Search = {
            id: "s1",
            title: "New search",
            status: "draft",
            status_line: "",
            brief: PLAN_BRIEF,
            rules: {
                answers: null,
                autonomy: null,
                credits: null,
                handoff: null,
                sequence: null,
                target: null,
            },
            effective: fixtureRules(),
            needs: 0,
            next_step: null,
            pipeline: {
                found: 0,
                approved: 0,
                contacted: 0,
                replied: 0,
                interested: 0,
                handed_off: 0,
                skipped: 0,
                declined: 0,
                in_outreach: 0,
            },
            created_at: "2026-11-28T10:00:00Z",
            started_at: null,
            closed_at: null,
            closed_reason: null,
        };
        const api = fakeApi({
            "POST /api/searches": { status: 201, body: search },
            "GET /api/searches/s1": { body: search },
            "POST /api/searches/s1/start": { body: { ...search, status: "running" } },
            "POST /api/searches/s1/pause": { body: { ...search, status: "paused" } },
            "POST /api/searches/s1/resume": { body: { ...search, status: "running" } },
            "POST /api/searches/s1/close": (body) => ({
                body: { ...search, status: "closed", closed_reason: body.reason },
            }),
            "PATCH /api/searches/s1": (body) => ({
                body: { ...search, rules: { ...search.rules, ...body.rules } },
            }),
        });
        restore = api.restore;
        expect((await createSearch()).id).toBe("s1");
        expect(api.calls[0]?.body).toEqual({ title: null });
        expect((await getSearch("s1")).title).toBe("New search");
        expect((await startSearch("s1")).status).toBe("running");
        expect((await pauseSearch("s1")).status).toBe("paused");
        expect((await resumeSearch("s1")).status).toBe("running");
        expect((await closeSearch("s1", "filled")).closed_reason).toBe("filled");
        expect((await setSearchRules("s1", { autonomy: "autopilot" })).rules).toMatchObject({
            autonomy: "autopilot",
        });
        expect(api.calls.at(-1)).toMatchObject({
            method: "PATCH",
            body: { rules: { autonomy: "autopilot" } },
        });
    });
});

describe("uploads", () => {
    const file = (name: string, size = 10, type = "") => ({ name, size, type });

    it("accepts PDFs and text files up to 10 MB", () => {
        expect(uploadProblem(file("jd.pdf"))).toBeNull();
        expect(uploadProblem(file("JD.TXT"))).toBeNull();
        expect(uploadProblem(file("notes.md"))).toBeNull();
        expect(uploadProblem(file("blob", 10, "application/pdf"))).toBeNull();
        expect(uploadProblem(file("jd.docx"))).toBe(
            "jd.docx isn't a PDF, CSV or text file. Attach a PDF, a .csv, a .txt or a .md file.",
        );
        expect(uploadProblem(file("empty.txt", 0))).toBe("empty.txt is empty.");
        expect(uploadProblem(file("big.pdf", UPLOAD_MAX_BYTES + 1))).toBe(
            "big.pdf is larger than 10 MB. Attach a smaller file or paste the text.",
        );
    });

    it("posts the file and returns what the API read from it", async () => {
        const api = fakeApi({
            "POST /api/files": {
                status: 201,
                body: {
                    key: "k1",
                    name: "jd.txt",
                    content_type: "text/plain",
                    size: 5,
                    pages: 1,
                    text: "hello",
                },
            },
        });
        restore = api.restore;
        const upload = await uploadFile(new File(["hello"], "jd.txt", { type: "text/plain" }));
        expect(upload).toMatchObject({ key: "k1", name: "jd.txt", pages: 1, text: "hello" });
        expect(api.calls[0]?.headers["content-type"]).toMatch(/^multipart\/form-data/);
    });
});
