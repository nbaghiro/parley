import type { ButtonHTMLAttributes, ComponentProps } from "react";

import { cx } from "./cx";

type ButtonVariant = "primary" | "default" | "ghost";
type ButtonSize = "sm" | "md" | "lg";

const VARIANTS: Record<ButtonVariant, string> = {
    primary: "border-pri bg-pri text-pri-ink hover:opacity-[.88]",
    default: "border-line2 bg-card text-ink hover:border-faint",
    ghost: "border-transparent bg-transparent text-mute hover:bg-soft2 hover:text-ink",
};

const SIZES: Record<ButtonSize, string> = {
    sm: "px-2.5 py-[5px] text-[13px] rounded-lg",
    md: "px-3 py-[7px] text-[13.5px] rounded-lg",
    lg: "px-[18px] py-[11px] text-[15px] rounded-[10px]",
};

type ButtonProps = ComponentProps<"button"> & {
    variant?: ButtonVariant;
    size?: ButtonSize;
    /** Shows the button as busy and blocks clicks, for a request in flight. */
    busy?: boolean;
};

export function Button({
    variant = "default",
    size = "md",
    busy = false,
    disabled = false,
    className,
    type = "button",
    children,
    ref,
    ...rest
}: ButtonProps) {
    return (
        <button
            ref={ref}
            type={type}
            disabled={disabled || busy}
            aria-busy={busy || undefined}
            className={cx(
                "inline-flex cursor-pointer items-center justify-center gap-1.5 border font-ui font-medium whitespace-nowrap transition-[background,border-color] duration-150",
                "disabled:cursor-default disabled:opacity-50",
                VARIANTS[variant],
                SIZES[size],
                className,
            )}
            {...rest}
        >
            {children}
        </button>
    );
}

export function IconButton({
    label,
    className,
    children,
    ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
    return (
        <button
            type="button"
            aria-label={label}
            title={label}
            className={cx(
                "grid size-8 flex-none cursor-pointer place-items-center rounded-lg border-0 bg-transparent text-mute hover:bg-soft2 hover:text-ink disabled:cursor-default disabled:opacity-50",
                className,
            )}
            {...rest}
        >
            {children}
        </button>
    );
}
