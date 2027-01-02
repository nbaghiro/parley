/* The pieces Ground rules and Settings share (d2's Ground rules): short sections of sentences
   with the values inline, so each rule reads the way Parley applies it, and the save bar that
   keeps an unsaved edit from being lost on the way out. */

import { AlertDialog } from "radix-ui";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { guardLeaving } from "@/lib/router";
import { Button } from "@/ui/Button";
import { FormNote } from "@/ui/Field";
import { cx } from "@/ui/cx";

export function Section({
    title,
    sub,
    right,
    children,
    id,
}: {
    title: string;
    sub?: string;
    right?: ReactNode;
    children: ReactNode;
    id?: string;
}) {
    return (
        <section className="mt-[34px]" id={id}>
            <h2 className="m-0 mb-2.5 flex items-baseline gap-2.5 text-sm font-semibold">
                {title}
                {sub ? <small className="text-[12.5px] font-normal text-faint">{sub}</small> : null}
                {right ? <span className="ml-auto self-center">{right}</span> : null}
            </h2>
            {children}
        </section>
    );
}

export function Sentence({ children, error }: { children: ReactNode; error?: string }) {
    return (
        <div className="border-t border-line px-4 py-[13px] first:border-t-0">
            <div className="flex flex-wrap items-center gap-x-1.5 gap-y-2 font-prose text-[16.5px] leading-[1.5]">
                {children}
            </div>
            {error ? <p className="m-0 mt-1.5 font-ui text-[12.5px] text-bad">{error}</p> : null}
        </div>
    );
}

export const inlineInput =
    "border-0 border-b-[1.5px] border-dashed border-line2 bg-transparent px-0.5 text-center font-prose text-[16.5px] font-semibold text-ink outline-none focus:border-acc aria-[invalid=true]:border-bad";

/** Save changes, with the last save's outcome. While the form has unsaved edits it stays in view
    at the foot of the page, and leaving the page (a link, Connect Gmail, closing the tab) asks
    first. */
export function SaveBar({
    dirty,
    saving,
    result,
    onSave,
}: {
    dirty: boolean;
    saving: boolean;
    result: { tone: "good" | "bad"; text: string } | null;
    onSave: () => void;
}) {
    const [leave, setLeave] = useState<(() => void) | null>(null);
    // Set once the recruiter chose Leave, so the browser's own prompt doesn't ask again.
    const leaving = useRef(false);

    useEffect(() => {
        if (!dirty) return;
        const release = guardLeaving((go) => {
            setLeave(() => go);
        });
        function onBeforeUnload(event: BeforeUnloadEvent) {
            if (!leaving.current) event.preventDefault();
        }
        window.addEventListener("beforeunload", onBeforeUnload);
        return () => {
            release();
            window.removeEventListener("beforeunload", onBeforeUnload);
        };
    }, [dirty]);

    return (
        <>
            <div
                data-testid="save-bar"
                className={cx(
                    "mt-8 flex items-center justify-end gap-3 max-md:flex-wrap",
                    (dirty || saving || result) &&
                        "sticky bottom-0 z-10 border-t border-line bg-bg py-3",
                )}
            >
                {result ? <FormNote tone={result.tone}>{result.text}</FormNote> : null}
                {dirty ? (
                    <span className="text-[12.5px] text-faint">You have unsaved changes.</span>
                ) : null}
                <Button
                    variant="primary"
                    size="sm"
                    onClick={onSave}
                    busy={saving}
                    disabled={!dirty}
                >
                    {saving ? "Saving" : "Save changes"}
                </Button>
            </div>
            <AlertDialog.Root
                open={leave !== null}
                onOpenChange={(open) => {
                    if (!open) setLeave(null);
                }}
            >
                <AlertDialog.Portal>
                    <AlertDialog.Overlay className="fixed inset-0 z-40 bg-[rgba(20,20,18,.32)]" />
                    <AlertDialog.Content className="fixed top-1/2 left-1/2 z-50 w-[min(420px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 rounded-2xl border border-line bg-card p-5 text-ink shadow-pop outline-none">
                        <AlertDialog.Title className="m-0 text-[16px] font-semibold">
                            Leave without saving your changes?
                        </AlertDialog.Title>
                        <AlertDialog.Description className="m-0 mt-1.5 text-[13.5px] text-mute">
                            The changes you made on this page haven't been saved yet. If you leave,
                            they're lost.
                        </AlertDialog.Description>
                        <div className="mt-4 flex justify-end gap-2">
                            <AlertDialog.Cancel asChild>
                                <Button size="sm">Stay</Button>
                            </AlertDialog.Cancel>
                            <AlertDialog.Action asChild>
                                <Button
                                    variant="primary"
                                    size="sm"
                                    onClick={() => {
                                        leaving.current = true;
                                        leave?.();
                                    }}
                                >
                                    Leave
                                </Button>
                            </AlertDialog.Action>
                        </div>
                    </AlertDialog.Content>
                </AlertDialog.Portal>
            </AlertDialog.Root>
        </>
    );
}
