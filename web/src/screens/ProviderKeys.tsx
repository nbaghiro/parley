/* Settings, "People search" (M3): the recruiter's own People Data Labs and Apollo keys. Each
   provider shows whether it's connected; a key is pasted, sent once and sealed by the API, and
   never shown again. Both are optional: without either, people come from LinkedIn imports. */

import { useCallback, useEffect, useId, useState } from "react";

import {
  KEY_PROVIDERS,
  connectionLine,
  keyProblem,
  listConnections,
  removeConnection,
  saveKey,
  type Connection,
  type KeyProvider,
} from "@/lib/api/connections";
import { describeError } from "@/lib/api/http";
import { useMe } from "@/lib/session";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { inputClass } from "@/ui/Field";
import { cx } from "@/ui/cx";

type ListState = { status: "loading" | "ready" | "failed"; error?: unknown };

export function ProviderKeys() {
  const me = useMe();
  // /api/me already lists the connections (without handles), so the rows render at once.
  const [connections, setConnections] = useState<Connection[]>(() => me.connections.map((c) => ({ ...c, handle: null })));
  const [list, setList] = useState<ListState>({ status: "loading" });

  const load = useCallback(() => {
    let live = true;
    listConnections().then(
      (rows) => {
        if (!live) return;
        setConnections(rows);
        setList({ status: "ready" });
      },
      (error: unknown) => live && setList({ status: "failed", error }),
    );
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => load(), [load]);

  function changed(provider: KeyProvider, next: Connection | null) {
    setConnections((all) => [...all.filter((c) => c.provider !== provider), ...(next ? [next] : [])]);
  }

  return (
    <>
      {list.status === "failed" ? (
        <div className="mb-2.5 flex items-center gap-3 rounded-[10px] border border-line bg-soft px-3 py-2">
          <p role="alert" className="m-0 flex-1 text-[13px] text-mute">
            {describeError(list.error, "Your connections couldn't be loaded.")}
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
      ) : null}
      <Card className="mt-0" aria-busy={list.status === "loading" || undefined}>
        {KEY_PROVIDERS.map((p) => (
          <ProviderRow
            key={p.id}
            provider={p}
            connection={connections.find((c) => c.provider === p.id)}
            onChange={(next) => changed(p.id, next)}
          />
        ))}
      </Card>
      <p className="m-0 mt-2.5 text-[12.5px] text-mute">
        Both are optional. Searches run on your own account with the provider, and Parley never shows a key again
        after it's saved. Without either, add people by pasting a LinkedIn profile or attaching the profile PDF or a
        Recruiter export in a search.
      </p>
    </>
  );
}

function ProviderRow({
  provider,
  connection,
  onChange,
}: {
  provider: (typeof KEY_PROVIDERS)[number];
  connection: Connection | undefined;
  onChange: (next: Connection | null) => void;
}) {
  const inputId = useId();
  const noteId = useId();
  const [editing, setEditing] = useState(false);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState<"save" | "remove" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const line = connectionLine(connection);
  const showForm = !connection || editing || connection.status === "failed";

  async function save() {
    const problem = keyProblem(key);
    setDone(null);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy("save");
    setError(null);
    try {
      const saved = await saveKey(provider.id, key);
      onChange(saved ?? { provider: provider.id, status: "ok", handle: null });
      setKey("");
      setEditing(false);
      setDone(`${provider.name} is connected.`);
    } catch (e) {
      setError(describeError(e, `The key couldn't be saved. Check it and try again.`));
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    setBusy("remove");
    setError(null);
    setDone(null);
    try {
      await removeConnection(provider.id);
      onChange(null);
      setEditing(false);
      setDone(`${provider.name} is disconnected. Searches no longer use it.`);
    } catch (e) {
      setError(describeError(e, `${provider.name} couldn't be disconnected. Try again.`));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section aria-label={provider.name} className="border-t border-line px-4 py-3.5 first:border-t-0">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1">
          <h3 className="m-0 text-[14px] font-semibold">{provider.name}</h3>
          <p className="mt-0.5 mb-0 text-[12.5px] text-mute">{provider.desc}</p>
          <p
            data-testid={`${provider.id}-status`}
            className={cx(
              "mt-1.5 mb-0 text-[12.5px] font-medium",
              line.tone === "good" ? "text-good" : line.tone === "bad" ? "text-bad" : "text-faint",
            )}
          >
            {line.text}
          </p>
        </div>
        {connection && !showForm ? (
          <div className="flex items-center gap-1.5">
            <Button size="sm" onClick={() => setEditing(true)} disabled={busy !== null}>
              Replace key
            </Button>
            <Button variant="ghost" size="sm" busy={busy === "remove"} onClick={() => {
remove().catch(() => undefined);
}}>
              Remove
            </Button>
          </div>
        ) : null}
      </div>
      {showForm ? (
        <form
          className="mt-3 flex flex-wrap items-start gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            save().catch(() => undefined);
          }}
        >
          <div className="min-w-[240px] flex-1">
            <label htmlFor={inputId} className="sr-only">
              {provider.name} API key
            </label>
            <input
              id={inputId}
              type="password"
              autoComplete="off"
              spellCheck={false}
              placeholder="Paste your API key"
              value={key}
              aria-invalid={error ? true : undefined}
              aria-describedby={noteId}
              onChange={(e) => {
                setKey(e.target.value);
                setError(null);
              }}
              onKeyDown={(e) => {
                if (e.key === "Escape" && editing) {
                  e.preventDefault();
                  setEditing(false);
                  setKey("");
                  setError(null);
                }
              }}
              className={cx(inputClass, "font-mono text-[13px]")}
            />
            <p id={noteId} className={cx("m-0 mt-1.5 text-[12.5px]", error ? "text-bad" : "text-faint")} role={error ? "alert" : undefined}>
              {error ?? provider.where}
            </p>
          </div>
          <Button type="submit" variant="primary" size="md" busy={busy === "save"} disabled={key.trim() === ""}>
            {busy === "save" ? "Saving" : "Save key"}
          </Button>
          {editing ? (
            <Button
              variant="ghost"
              size="md"
              onClick={() => {
                setEditing(false);
                setKey("");
                setError(null);
              }}
            >
              Cancel
            </Button>
          ) : null}
          {connection?.status === "failed" ? (
            <Button variant="ghost" size="md" busy={busy === "remove"} onClick={() => {
remove().catch(() => undefined);
}}>
              Remove
            </Button>
          ) : null}
        </form>
      ) : null}
      {done ? (
        <p role="status" className="m-0 mt-2 text-[12.5px] text-good">
          {done}
        </p>
      ) : null}
    </section>
  );
}
