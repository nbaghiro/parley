/* The block list (plan 8 and 10, M4): addresses and LinkedIn profiles Parley never contacts, one
   list across channels. A bounce, a complaint or an unsubscribe adds a row; the recruiter can add
   one by hand.

   `GET /api/blocks` lists the recruiter's rows, `POST /api/blocks {value}` adds one (reason
   `manual`), and `DELETE /api/blocks/{id}` removes one. Rows from an unsubscribe, a bounce or a
   complaint stay: removing them would contact someone who asked not to be. */

import { request } from "./conversation";

export type BlockReason = "opt_out" | "bounce" | "complaint" | "manual";
export type Block = { id: string; value: string; reason: BlockReason; createdAt: string | null };

const REASONS: readonly BlockReason[] = ["opt_out", "bounce", "complaint", "manual"];

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function toBlock(raw: unknown): Block | null {
  if (!isObject(raw)) return null;
  const id = typeof raw.id === "string" ? raw.id : "";
  const value = typeof raw.value === "string" ? raw.value : "";
  if (!id || !value) return null;
  return {
    id,
    value,
    reason: REASONS.includes(raw.reason as BlockReason) ? (raw.reason as BlockReason) : "manual",
    createdAt: typeof raw.created_at === "string" ? raw.created_at : null,
  };
}

/** Rows from a bare list or `{blocks: [...]}`, newest first. */
export function toBlocks(body: unknown): Block[] {
  const rows = Array.isArray(body) ? body : isObject(body) && Array.isArray(body.blocks) ? body.blocks : [];
  return rows
    .map(toBlock)
    .filter((b): b is Block => b !== null)
    .sort((a, b) => (b.createdAt ?? "").localeCompare(a.createdAt ?? ""));
}

export const REASON_LABELS: Record<BlockReason, string> = {
  opt_out: "Unsubscribed",
  bounce: "Bounced",
  complaint: "Marked as spam",
  manual: "Added by you",
};

/** Only rows the recruiter added can be removed. */
export function canRemove(block: Pick<Block, "reason">): boolean {
  return block.reason === "manual";
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** An email address (lowercased) or a LinkedIn profile URL (https, no query), or null. */
export function normaliseBlock(value: string): string | null {
  const v = value.trim();
  if (!v) return null;
  if (EMAIL.test(v)) return v.toLowerCase();
  const withScheme = /^[a-z]+:\/\//i.test(v) ? v : `https://${v}`;
  try {
    const url = new URL(withScheme);
    const host = url.hostname.toLowerCase();
    if ((host === "linkedin.com" || host.endsWith(".linkedin.com")) && /^\/in\/[^/]+/.test(url.pathname)) {
      return `https://www.linkedin.com${url.pathname.replace(/\/+$/, "")}`;
    }
  } catch {
    return null;
  }
  return null;
}

/** What's wrong with a value before it's sent, or null. */
export function blockProblem(value: string, existing: readonly Block[] = []): string | null {
  if (!value.trim()) return "Enter an email address or a LinkedIn profile URL.";
  const normal = normaliseBlock(value);
  if (!normal) return "That isn't an email address or a LinkedIn profile URL (linkedin.com/in/...).";
  if (existing.some((b) => b.value.toLowerCase() === normal.toLowerCase())) return "That's already on the list.";
  return null;
}

export async function listBlocks(): Promise<Block[]> {
  return toBlocks(await request<unknown>("GET", "/api/blocks"));
}

export async function addBlock(value: string): Promise<Block | null> {
  const normal = normaliseBlock(value) ?? value.trim();
  return toBlock(await request<unknown>("POST", "/api/blocks", { json: { value: normal } }));
}

export async function removeBlock(id: string): Promise<void> {
  await request<unknown>("DELETE", `/api/blocks/${encodeURIComponent(id)}`);
}
