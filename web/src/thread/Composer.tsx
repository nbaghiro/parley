/* The composer (product.md, Design system): an auto-growing textarea, an attach button, the line
   saying what Parley may do on its own, and send. Suggestion chips sit above it when there are any.
   */

import {
    useLayoutEffect,
    useRef,
    type KeyboardEvent,
    type RefObject,
    type SubmitEvent,
} from "react";

import { UPLOAD_TYPES } from "@/lib/api/conversation";
import { shouldSubmit } from "@/lib/keys";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

import type { Attachment } from "./attachments";

interface ComposerProps {
    value: string;
    onChange: (value: string) => void;
    onSubmit: (value: string) => void;
    placeholder?: string;
    /** The larger Today variant (d8 home prompt). */
    big?: boolean;
    /** "You approve every message before it sends", from the recruiter's rules. */
    autonomy?: string;
    chips?: string[];
    /** Called with the files the recruiter picked. Without it the attach button is off. */
    onAttach?: (files: File[]) => void;
    /** Files attached to the next message, shown as chips above the text. */
    attachments?: Attachment[];
    onRemoveAttachment?: (id: string) => void;
    busy?: boolean;
    label?: string;
    /** Why the attach button is off, for its tooltip. */
    attachOffNote?: string;
    ref: RefObject<HTMLTextAreaElement | null>;
}

const MAX_HEIGHT = 240;

export function Composer({
    value,
    onChange,
    onSubmit,
    placeholder = "Ask Parley or give an instruction",
    big = false,
    autonomy,
    chips = [],
    onAttach,
    attachments = [],
    onRemoveAttachment,
    busy = false,
    label = "Message Parley",
    attachOffNote = "Attaching files isn't available here",
    ref: area,
}: ComposerProps) {
    const picker = useRef<HTMLInputElement>(null);
    const minHeight = big ? 52 : 26;

    useLayoutEffect(() => {
        const el = area.current;
        if (!el) return;
        el.style.height = "auto";
        el.style.height = `${String(Math.min(MAX_HEIGHT, Math.max(minHeight, el.scrollHeight)))}px`;
    }, [area, value, minHeight]);

    const uploading = attachments.some((a) => a.status === "uploading");
    const hasFiles = attachments.some((a) => a.status === "ready");
    const empty = value.trim() === "" && !hasFiles;
    const canAttach = Boolean(onAttach);

    function submit(event?: SubmitEvent<HTMLFormElement>) {
        event?.preventDefault();
        if (empty || busy || uploading) return;
        onSubmit(value.trim());
    }

    function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
        if (shouldSubmit(event.nativeEvent)) {
            event.preventDefault();
            submit();
        }
    }

    const chipRow = chips.length ? (
        <div className={cx("flex flex-wrap gap-1.5", big ? "mt-3.5 justify-center" : "mb-2.5")}>
            {chips.map((chip) => (
                <button
                    key={chip}
                    type="button"
                    onClick={() => {
                        onChange(chip);
                        area.current?.focus();
                    }}
                    className="cursor-pointer rounded-full border border-line bg-card px-3 py-[5px] text-[12.5px] text-mute hover:border-line2 hover:text-ink"
                >
                    {chip}
                </button>
            ))}
        </div>
    ) : null;

    return (
        <div>
            {big ? null : chipRow}
            <form
                onSubmit={submit}
                // Lets a page change move the composer instead of swapping it (lib/pending.ts).
                style={{ viewTransitionName: "composer" }}
                className={cx(
                    "border border-line2 bg-card shadow-comp",
                    big
                        ? "rounded-[18px] pt-4 pr-3.5 pb-2.5 pl-[18px]"
                        : "rounded-2xl pt-3 pr-3 pb-2 pl-4",
                )}
            >
                {attachments.length ? (
                    <ul
                        aria-label="Attached files"
                        className="m-0 mb-2 flex list-none flex-wrap gap-1.5 p-0"
                    >
                        {attachments.map((a) => (
                            <li
                                key={a.id}
                                className={cx(
                                    "inline-flex max-w-full items-center gap-1.5 rounded-lg border py-1 pr-1 pl-2 text-[12.5px]",
                                    a.status === "failed"
                                        ? "border-[color-mix(in_srgb,var(--bad)_35%,transparent)] text-bad"
                                        : "border-line bg-soft text-ink",
                                )}
                            >
                                <Icon name={a.status === "failed" ? "alert" : "file"} size={13} />
                                <span className="truncate">{a.name}</span>
                                <span className="flex-none text-faint">
                                    {a.status === "uploading"
                                        ? "Uploading"
                                        : a.status === "failed"
                                          ? ""
                                          : a.pagesLabel}
                                </span>
                                {onRemoveAttachment ? (
                                    <button
                                        type="button"
                                        aria-label={`Remove ${a.name}`}
                                        onClick={() => {
                                            onRemoveAttachment(a.id);
                                        }}
                                        className="grid size-5 cursor-pointer place-items-center rounded border-0 bg-transparent text-mute hover:bg-soft2 hover:text-ink"
                                    >
                                        <Icon name="x" size={12} />
                                    </button>
                                ) : null}
                            </li>
                        ))}
                    </ul>
                ) : null}
                {attachments
                    .filter((a) => a.status === "failed")
                    .map((a) => (
                        <p key={a.id} role="alert" className="m-0 mb-2 text-[12.5px] text-bad">
                            {a.error}
                        </p>
                    ))}
                <textarea
                    ref={area}
                    value={value}
                    onChange={(e) => {
                        onChange(e.target.value);
                    }}
                    onKeyDown={onKeyDown}
                    placeholder={placeholder}
                    aria-label={label}
                    rows={1}
                    className={cx(
                        "block w-full resize-none border-0 bg-transparent font-ui text-ink outline-none placeholder:text-faint",
                        big ? "text-[16.5px] leading-[1.5]" : "text-[15px] leading-[1.5]",
                    )}
                    style={{ height: minHeight }}
                />
                <div className="mt-1.5 flex items-center gap-2">
                    <button
                        type="button"
                        aria-label="Attach a file"
                        title={canAttach ? "Attach a PDF, CSV or text file" : attachOffNote}
                        disabled={!canAttach || busy}
                        onClick={() => picker.current?.click()}
                        className="grid size-8 cursor-pointer place-items-center rounded-lg border-0 bg-transparent text-mute hover:bg-soft2 hover:text-ink disabled:cursor-default disabled:opacity-40 disabled:hover:bg-transparent"
                    >
                        <Icon name="plus" size={17} />
                    </button>
                    {canAttach ? (
                        <input
                            ref={picker}
                            type="file"
                            multiple
                            accept={UPLOAD_TYPES}
                            className="hidden"
                            data-testid="attach-input"
                            aria-hidden="true"
                            tabIndex={-1}
                            onChange={(e) => {
                                const files = Array.from(e.target.files ?? []);
                                e.target.value = "";
                                if (files.length) onAttach?.(files);
                            }}
                        />
                    ) : null}
                    {autonomy ? (
                        <span className="app-comp-rule flex min-w-0 items-center gap-1.5 truncate text-xs text-faint">
                            <span
                                aria-hidden="true"
                                className="size-1.5 flex-none rounded-full bg-good"
                            />
                            {autonomy}
                        </span>
                    ) : null}
                    <button
                        type="submit"
                        aria-label="Send"
                        disabled={empty || busy || uploading}
                        className="ml-auto grid size-8 flex-none cursor-pointer place-items-center rounded-[10px] border-0 bg-pri text-pri-ink disabled:cursor-default disabled:opacity-40"
                    >
                        <Icon name="arrowUp" size={17} stroke={2.2} />
                    </button>
                </div>
            </form>
            {big ? chipRow : null}
        </div>
    );
}
