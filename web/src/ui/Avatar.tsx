import { useState, type CSSProperties } from "react";

import { avatarHue, initials } from "@/lib/format";

import { cx } from "./cx";

const SIZES = {
    sm: "size-6 text-[10px]",
    md: "size-[30px] text-[11.5px]",
    lg: "size-[52px] text-[17px]",
} as const;

/** A profile photo when there is one, otherwise initials on a soft tint of a hue derived from the
 *  person, readable in both themes. A photo that fails to load falls back to the initials. */
export function Avatar({
    name,
    seed,
    src,
    size = "md",
}: {
    name: string;
    seed?: string;
    src?: string | null;
    size?: keyof typeof SIZES;
}) {
    const [failed, setFailed] = useState<string | null>(null);
    if (src && failed !== src) {
        return (
            <img
                src={src}
                alt=""
                aria-hidden="true"
                referrerPolicy="no-referrer"
                onError={() => {
                    setFailed(src);
                }}
                className={cx("flex-none rounded-full bg-soft object-cover", SIZES[size])}
            />
        );
    }
    const style: CSSProperties = { "--h": avatarHue(seed ?? name) };
    return (
        <span
            aria-hidden="true"
            style={style}
            className={cx(
                "inline-grid flex-none place-items-center rounded-full font-semibold",
                "bg-[hsl(var(--h)_45%_var(--av-l))] text-[hsl(var(--h)_45%_var(--av-t))]",
                SIZES[size],
            )}
        >
            {initials(name)}
        </span>
    );
}
