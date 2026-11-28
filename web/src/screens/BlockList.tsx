/* Settings, "Never contact" (M4): one block list across email and LinkedIn. Unsubscribes, bounces
   and spam complaints land here on their own and stay; the recruiter can add an address or a
   LinkedIn profile by hand and remove the ones they added. Every send is checked against it. */

import { useCallback, useEffect, useId, useState } from "react";

import { REASON_LABELS, addBlock, blockProblem, canRemove, listBlocks, removeBlock, type Block } from "@/lib/api/blocks";
import { describeError } from "@/lib/api/http";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

type ListState = { status: "loading" } | { status: "ready" } | { status: "failed"; error: unknown };

function addedOn(iso: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
  if (date.getFullYear() !== new Date().getFullYear()) opts.year = "numeric";
  return date.toLocaleDateString("en-US", opts);
}

export function BlockList() {
  const inputId = useId();
  const noteId = useId();
  const [blocks, setBlocks] = useState<Block[]>([]);
  const [list, setList] = useState<ListState>({ status: "loading" });
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(() => {
    let live = true;
    listBlocks().then(
      (rows) => {
        if (!live) return;
        setBlocks(rows);
        setList({ status: "ready" });
      },
      (e: unknown) => live && setList({ status: "failed", error: e }),
    );
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => load(), [load]);

  async function add() {
    setDone(null);
    const problem = blockProblem(value, blocks);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy("add");
    setError(null);
    try {
      const added = await addBlock(value);
      if (added) setBlocks((all) => [added, ...all.filter((b) => b.id !== added.id)]);
      else load();
      setValue("");
      setDone(`${added?.value ?? "That address"} is on the list. Parley won't contact it.`);
    } catch (e) {
      setError(describeError(e, "That couldn't be added. Try again."));
    } finally {
      setBusy(null);
    }
  }

  async function remove(block: Block) {
    setBusy(block.id);
    setError(null);
    setDone(null);
    try {
      await removeBlock(block.id);
      setBlocks((all) => all.filter((b) => b.id !== block.id));
      setDone(`${block.value} is off the list.`);
    } catch (e) {
      setError(describeError(e, `${block.value} couldn't be removed. Try again.`));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card className="mt-0" label="Never contact" aria-busy={list.status === "loading" || undefined}>
      {list.status === "failed" ? (
        <div className="flex items-center gap-3 px-4 py-3">
          <p role="alert" className="m-0 flex-1 text-[13px] text-mute">
            {describeError(list.error, "The list couldn't be loaded.")}
          </p>
          <Button
            size="sm"
            onClick={() => {
              setList({ status: "loading" });
              load();
            }}
          >
            Try again
          </Button>
        </div>
      ) : list.status === "loading" ? (
        <div className="px-4 py-3.5" aria-label="Loading the list">
          <div className="h-2.5 w-[48%] animate-pulse rounded-[5px] bg-soft2" />
          <div className="mt-3 h-2.5 w-[36%] animate-pulse rounded-[5px] bg-soft2" />
        </div>
      ) : blocks.length === 0 ? (
        <p className="m-0 px-4 py-3.5 text-[13.5px] text-mute">
          No one yet. When someone unsubscribes or an email bounces, the address is added here.
        </p>
      ) : (
        <ul aria-label="Blocked addresses" className="m-0 list-none p-0">
          {blocks.map((b) => (
            <li key={b.id} className="flex items-center gap-3 border-t border-line px-4 py-2.5 first:border-t-0">
              <span className="text-faint">
                <Icon name={b.value.includes("@") ? "mail" : "linkedin"} size={14} />
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13.5px] font-medium">{b.value}</div>
                <div className="text-[12px] text-faint">
                  {REASON_LABELS[b.reason]}
                  {addedOn(b.createdAt) ? `, ${addedOn(b.createdAt)}` : ""}
                </div>
              </div>
              {canRemove(b) ? (
                <Button variant="ghost" size="sm" busy={busy === b.id} disabled={busy !== null} aria-label={`Remove ${b.value}`} onClick={() => void remove(b)}>
                  Remove
                </Button>
              ) : (
                <span className="text-[12px] text-faint" title="People who unsubscribed or bounced stay on the list.">
                  Stays on the list
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <form
        className="flex flex-wrap items-start gap-2 border-t border-line px-4 py-2.5"
        onSubmit={(e) => {
          e.preventDefault();
          void add();
        }}
      >
        <div className="min-w-[220px] flex-1">
          <label htmlFor={inputId} className="sr-only">
            Email address or LinkedIn profile URL
          </label>
          <input
            id={inputId}
            value={value}
            placeholder="name@company.com or linkedin.com/in/..."
            autoComplete="off"
            spellCheck={false}
            aria-invalid={error ? true : undefined}
            aria-describedby={noteId}
            onChange={(e) => {
              setValue(e.target.value);
              setError(null);
            }}
            className="w-full border-0 bg-transparent py-1 text-[14px] text-ink outline-none placeholder:text-faint"
          />
          <p
            id={noteId}
            role={error ? "alert" : done ? "status" : undefined}
            className={cx("m-0 text-[12.5px]", error ? "text-bad" : done ? "text-good" : "sr-only")}
          >
            {error ?? done ?? "Parley never emails or drafts a LinkedIn note to anyone on this list."}
          </p>
        </div>
        <Button type="submit" size="sm" aria-label="Add to the list" busy={busy === "add"} disabled={value.trim() === "" || busy !== null}>
          <Icon name="plus" size={14} /> Add
        </Button>
      </form>
    </Card>
  );
}
