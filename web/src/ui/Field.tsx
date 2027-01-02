import { useId, type ComponentProps, type ReactNode } from "react";

import { cx } from "./cx";

export const inputClass =
    "w-full rounded-[10px] border border-line2 bg-card px-3 py-[9px] text-[14px] text-ink outline-none placeholder:text-faint focus:border-acc focus:shadow-[0_0_0_3px_var(--acc-soft)] aria-[invalid=true]:border-bad";

type FieldProps = ComponentProps<"input"> & {
    label: string;
    hint?: ReactNode;
    error?: string;
    /** Text or a link on the right of the label, for "Forgot your password?". */
    aside?: ReactNode;
};

/** A labelled text input with its hint or error underneath, wired up for screen readers. */
export function Field({ label, hint, error, aside, id, className, ref, ...rest }: FieldProps) {
    const auto = useId();
    const inputId = id ?? auto;
    const noteId = `${inputId}-note`;
    return (
        <div className={cx("flex flex-col gap-1.5", className)}>
            <div className="flex items-baseline justify-between gap-3">
                <label htmlFor={inputId} className="text-[13px] font-medium text-ink">
                    {label}
                </label>
                {aside}
            </div>
            <input
                ref={ref}
                id={inputId}
                aria-invalid={error ? true : undefined}
                aria-describedby={error || hint ? noteId : undefined}
                className={inputClass}
                {...rest}
            />
            {error ? (
                <p id={noteId} className="m-0 text-[12.5px] text-bad">
                    {error}
                </p>
            ) : hint ? (
                <p id={noteId} className="m-0 text-[12.5px] text-faint">
                    {hint}
                </p>
            ) : null}
        </div>
    );
}

/** A line of feedback above a form: an error from the API, or a confirmation. */
export function FormNote({
    tone = "bad",
    children,
}: {
    tone?: "bad" | "good" | "neutral";
    children: ReactNode;
}) {
    return (
        <p
            role={tone === "bad" ? "alert" : "status"}
            className={cx(
                "m-0 rounded-[10px] border px-3 py-2.5 text-[13px] leading-[1.5]",
                tone === "bad" &&
                    "border-[color-mix(in_srgb,var(--bad)_30%,transparent)] bg-[color-mix(in_srgb,var(--bad)_8%,transparent)] text-bad",
                tone === "good" &&
                    "border-[color-mix(in_srgb,var(--good)_30%,transparent)] bg-[color-mix(in_srgb,var(--good)_8%,transparent)] text-good",
                tone === "neutral" && "border-line bg-soft text-mute",
            )}
        >
            {children}
        </p>
    );
}
