import { afterEach, describe, expect, it } from "vitest";

import { fakeApi } from "@/test/fakeApi";

import {
  act,
  cardKey,
  createSearch,
  getCards,
  getSearch,
  listMessages,
  setSearchStatus,
  toCard,
  toCards,
  toThreadPage,
  uploadFile,
  uploadProblem,
  UPLOAD_MAX_BYTES,
} from "./conversation";
import { ApiError } from "./http";

let restore: (() => void) | undefined;
afterEach(() => restore?.());

const msg = (id: string, at: string, extra: object = {}) => ({
  id,
  search_id: "s1",
  candidate_id: null,
  channel: "chat",
  speaker: "planner",
  subject: null,
  body: "Hi",
  cards: [],
  status: null,
  created_at: at,
  ...extra,
});

describe("toThreadPage", () => {
  it("reads the API's page, oldest first, with the cursor", () => {
    const page = toThreadPage({ messages: [msg("b", "2026-11-28T10:00:00Z"), msg("a", "2026-11-28T09:00:00Z")], before: "a" });
    expect(page.messages.map((m) => m.id)).toEqual(["a", "b"]);
    expect(page.before).toBe("a");
  });

  it("accepts a bare list and drops malformed cards", () => {
    const page = toThreadPage([msg("a", "2026-11-28T09:00:00Z", { cards: [{ type: "plan", ref: "search:s1" }, { type: 3 }], body: null })]);
    expect(page.before).toBeNull();
    expect(page.messages[0]?.cards).toEqual([{ type: "plan", ref: "search:s1" }]);
    expect(page.messages[0]?.body).toBe("");
    expect(toThreadPage(null)).toEqual({ messages: [], before: null });
  });
});

describe("cards", () => {
  it("keeps a flat API card's fields as its data and its key", () => {
    const raw = { type: "plan", ref: "search:s1", key: "plan:search:s1", title: "Payments", status: "draft" };
    expect(toCard(raw)).toEqual({ type: "plan", ref: "search:s1", key: "plan:search:s1", data: raw });
  });

  it("derives a missing key or ref from the other", () => {
    expect(toCard({ type: "file", ref: "file:k1", data: { name: "jd.pdf" } })).toMatchObject({ key: "file:file:k1", data: { name: "jd.pdf" } });
    expect(toCard({ key: "notice:log:n1" })).toMatchObject({ type: "notice", ref: "log:n1" });
    expect(cardKey("plan", "search:s1")).toBe("plan:search:s1");
    expect(() => toCard("nope")).toThrow(ApiError);
  });

  it("reads lists, wrapped lists and maps of cards", () => {
    const card = { type: "plan", ref: "search:s1", key: "plan:search:s1" };
    expect(toCards([card])).toHaveLength(1);
    expect(toCards({ cards: [card] })).toHaveLength(1);
    expect(toCards({ "plan:search:s1": { type: "plan", ref: "search:s1" } })[0]?.key).toBe("plan:search:s1");
  });

  it("asks for cards by key and acts by key", async () => {
    const api = fakeApi({
      "GET /api/cards": (_body, url) => ({ body: url.searchParams.getAll("ref").map((key) => ({ key, type: key.split(":")[0], ref: key.slice(key.indexOf(":") + 1) })) }),
      "POST /api/act": (body) => ({ body: { type: "plan", ref: "search:s1", key: (body as { ref: string }).ref, status: "live" } }),
    });
    restore = api.restore;
    expect(await getCards([])).toEqual([]);
    const cards = await getCards(["plan:search:s1", "file:file:k1"]);
    expect(cards.map((c) => c.key)).toEqual(["plan:search:s1", "file:file:k1"]);
    const card = await act("start", "plan:search:s1");
    expect(card.data).toMatchObject({ status: "live" });
    expect(api.calls.at(-1)).toMatchObject({ method: "POST", path: "/api/act", body: { verb: "start", ref: "plan:search:s1", args: {} } });
  });

  it("throws the API's refusal from an action", async () => {
    restore = fakeApi({ "POST /api/act": { status: 409, body: { detail: { code: "action_refused", message: "Before starting: Add the job title." } } } }).restore;
    const error = (await act("start", "plan:search:s1").catch((e: unknown) => e)) as ApiError;
    expect(error.status).toBe(409);
    expect(error.detail).toEqual({ code: "action_refused", message: "Before starting: Add the job title." });
  });
});

describe("messages and searches", () => {
  it("reads a thread page with the cursor", async () => {
    const api = fakeApi({ "GET /api/messages": { body: { messages: [], before: null } } });
    restore = api.restore;
    await listMessages("s1", "m9");
    expect(api.calls[0]?.path).toBe("/api/messages");
  });

  it("passes the search and cursor as the query", async () => {
    let query = "";
    restore = fakeApi({
      "GET /api/messages": (_b, url) => {
        query = url.search;
        return { body: { messages: [], before: null } };
      },
    }).restore;
    await listMessages("s1", "m9");
    expect(query).toBe("?search=s1&before=m9");
    await listMessages(null, "m3");
    expect(query).toBe("?today=1&before=m3");
  });

  it("creates, reads and pauses a search", async () => {
    const search = { id: "s1", title: "New search", status: "draft", brief: {}, next_source_at: null, created_at: "2026-11-28T10:00:00Z" };
    const api = fakeApi({
      "POST /api/searches": { status: 201, body: search },
      "GET /api/searches/s1": { body: search },
      "PATCH /api/searches/s1": (body) => ({ body: { ...search, ...(body as object) } }),
    });
    restore = api.restore;
    expect((await createSearch()).id).toBe("s1");
    expect(api.calls[0]?.body).toEqual({ title: null });
    expect((await getSearch("s1")).title).toBe("New search");
    expect((await setSearchStatus("s1", "paused")).status).toBe("paused");
  });
});

describe("uploads", () => {
  const file = (name: string, size = 10, type = "") => ({ name, size, type });

  it("accepts PDFs and text files up to 10 MB", () => {
    expect(uploadProblem(file("jd.pdf"))).toBeNull();
    expect(uploadProblem(file("JD.TXT"))).toBeNull();
    expect(uploadProblem(file("notes.md"))).toBeNull();
    expect(uploadProblem(file("blob", 10, "application/pdf"))).toBeNull();
    expect(uploadProblem(file("jd.docx"))).toBe("jd.docx isn't a PDF, CSV or text file. Attach a PDF, a .csv, a .txt or a .md file.");
    expect(uploadProblem(file("empty.txt", 0))).toBe("empty.txt is empty.");
    expect(uploadProblem(file("big.pdf", UPLOAD_MAX_BYTES + 1))).toBe("big.pdf is larger than 10 MB. Attach a smaller file or paste the text.");
  });

  it("posts the file and returns what the API read from it", async () => {
    const api = fakeApi({ "POST /api/files": { status: 201, body: { key: "k1", name: "jd.txt", content_type: "text/plain", size: 5, pages: 1, text: "hello" } } });
    restore = api.restore;
    const upload = await uploadFile(new File(["hello"], "jd.txt", { type: "text/plain" }));
    expect(upload).toEqual({ key: "k1", name: "jd.txt", pages: 1, text: "hello" });
    expect(api.calls[0]?.headers["content-type"]).toMatch(/^multipart\/form-data/);
  });
});
