/* Files attached to the next message: each is uploaded as soon as it's picked (POST /api/files),
   so sending only has to pass the keys. */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { uploadFile, uploadProblem, type Upload } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { pagesLabel } from "@/lib/format";

export type Attachment = { id: string; name: string; pagesLabel: string } & (
    | { status: "uploading" }
    | { status: "ready"; upload: Upload }
    | { status: "failed"; error: string }
);

let counter = 0;

/** The most files one message takes (`MAX_FILES` in api/app/routes/chat.py). */
const MAX_ATTACHMENTS = 5;

export function useAttachments(upload: (file: File) => Promise<Upload> = uploadFile) {
    const [items, setItems] = useState<Attachment[]>([]);
    const current = useRef(items);
    useEffect(() => {
        current.current = items;
    });

    const add = useCallback(
        (files: File[]) => {
            let kept = current.current.filter((a) => a.status !== "failed").length;
            for (const file of files) {
                counter += 1;
                const id = `a${String(counter)}`;
                const problem =
                    kept >= MAX_ATTACHMENTS
                        ? `${file.name} wasn't attached. A message takes up to five files.`
                        : uploadProblem(file);
                if (problem) {
                    setItems((all) => [
                        ...all,
                        { id, name: file.name, status: "failed", error: problem, pagesLabel: "" },
                    ]);
                    continue;
                }
                kept += 1;
                setItems((all) => [
                    ...all,
                    { id, name: file.name, status: "uploading", pagesLabel: "" },
                ]);
                upload(file).then(
                    (result) => {
                        setItems((all) =>
                            all.map((a) =>
                                a.id === id
                                    ? {
                                          id,
                                          status: "ready",
                                          upload: result,
                                          name: result.name,
                                          pagesLabel: pagesLabel(result.pages),
                                      }
                                    : a,
                            ),
                        );
                    },
                    (error: unknown) => {
                        setItems((all) =>
                            all.map((a) =>
                                a.id === id
                                    ? {
                                          id,
                                          name: a.name,
                                          pagesLabel: a.pagesLabel,
                                          status: "failed",
                                          error: `${file.name} couldn't be uploaded. ${describeError(error, "Try again.")}`,
                                      }
                                    : a,
                            ),
                        );
                    },
                );
            }
        },
        [upload],
    );

    const remove = useCallback((id: string) => {
        setItems((all) => all.filter((a) => a.id !== id));
    }, []);
    /** Empty the list for a send, and get back a way to put it back if the send is refused. */
    const take = useCallback(() => {
        const taken = current.current;
        setItems([]);
        return () => {
            setItems((all) => [...taken, ...all]);
        };
    }, []);

    // One object per change of the list, so callers can depend on it.
    return useMemo(() => {
        const ready = items.flatMap((a) => (a.status === "ready" ? [a.upload] : []));
        return { items, ready, add, remove, take };
    }, [items, add, remove, take]);
}
