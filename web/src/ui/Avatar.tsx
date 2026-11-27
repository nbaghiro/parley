import type { CSSProperties } from "react";

import { avatarHue, initials } from "@/lib/format";

import { cx } from "./cx";

const SIZES = { sm: "size-6 text-[10px]", md: "size-[30px] text-[11.5px]", lg: "size-[52px] text-[17px]" } as const;

/** Initials on a soft tint of a hue derived from the person, readable in both themes. */
export function Avatar({ name, seed, size = "md" }: { name: string; seed?: string; size?: keyof typeof SIZES }) {
  const style = { "--h": avatarHue(seed ?? name) } as CSSProperties;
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
