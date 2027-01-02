/* The file card (product.md, Cards; d2's attachment): the file's name, its page count and its first
   lines. Open runs the card's `open` action, which returns the whole extracted text. */

import { useState, type ReactNode } from "react";

import type { CardOf } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { pagesLabel } from "@/lib/format";
import { Button } from "@/ui/Button";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

import type { CardProps } from "./types";

export function FileCard({ card: file, act }: CardProps<CardOf<"file">>) {
    const preview = file.lines.join("\n") || (file.text ?? "");
    const [open, setOpen] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function toggle() {
        if (open) {
            setOpen(false);
            return;
        }
        if (file.text !== null) {
            setOpen(true);
            return;
        }
        setBusy(true);
        setError(null);
        try {
            await act("open");
            setOpen(true);
        } catch (e) {
            setError(describeError(e, "The file couldn't be opened. Try again."));
        } finally {
            setBusy(false);
        }
    }

    return (
        <FileFrame name={file.name} pages={file.pages}>
            <FileText text={open && file.text !== null ? file.text : preview} clipped={!open} />
            {error ? (
                <p role="alert" className="mt-1 mb-0 text-[12.5px] text-bad">
                    {error}
                </p>
            ) : null}
            {preview ? (
                <Button
                    variant="ghost"
                    size="sm"
                    className="mt-1 -ml-2.5"
                    aria-expanded={open}
                    busy={busy}
                    onClick={() => {
                        toggle().catch(() => undefined);
                    }}
                >
                    {open ? "Show less" : busy ? "Opening" : "Open"}
                </Button>
            ) : null}
        </FileFrame>
    );
}

/** A file the recruiter just attached, under their bubble while the message sends. */
export function FileChip({
    name,
    pages,
    text,
    className,
}: {
    name: string;
    pages: number | null;
    text: string;
    className?: string;
}) {
    return (
        <FileFrame name={name} pages={pages} className={className}>
            {text ? <FileText text={text} clipped /> : null}
        </FileFrame>
    );
}

function FileFrame({
    name,
    pages,
    className,
    children,
}: {
    name: string;
    pages: number | null;
    className?: string;
    children: ReactNode;
}) {
    const pageText = pagesLabel(pages);
    return (
        <section
            aria-label={`File: ${name}`}
            data-card="file"
            className={cx(
                "mt-2 flex gap-3 rounded-xl border border-line bg-card px-3.5 py-3 text-left",
                className,
            )}
        >
            <span className="grid h-10 w-[34px] flex-none place-items-center rounded-md bg-soft text-mute">
                <Icon name="file" size={18} />
            </span>
            <div className="min-w-0 flex-1">
                <div className="flex items-baseline gap-2">
                    <b className="truncate text-[13.5px] font-semibold">{name}</b>
                    {pageText ? (
                        <span className="flex-none font-mono text-[11.5px] text-faint">
                            {pageText}
                        </span>
                    ) : null}
                </div>
                {children}
            </div>
        </section>
    );
}

function FileText({ text, clipped }: { text: string; clipped: boolean }) {
    if (!text)
        return (
            <p className="mt-1 mb-0 text-[12.5px] text-faint">
                No text could be read from this file.
            </p>
        );
    return (
        <pre
            className={cx(
                "mt-2 mb-0 font-ui text-[12.5px] leading-[1.55] whitespace-pre-wrap text-mute",
                clipped &&
                    "max-h-24 overflow-hidden [mask-image:linear-gradient(#000_60%,transparent)]",
            )}
        >
            {text}
        </pre>
    );
}
