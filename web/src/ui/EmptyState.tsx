/* Empty states, in the same shape as Today's Needs you card when nothing is waiting: a quiet
   card with a header (an icon, a name and its state) and one row with a small icon tile and a
   sentence on what will show up. EmptyRow is that row on its own, for an empty list inside a
   card on Settings and Ground rules. */

import type { ReactNode } from "react";

import { cx } from "./cx";
import { Icon, type IconName } from "./Icon";

export function EmptyState({
    icon,
    title,
    status,
    rowIcon = "check",
    action,
    lead,
    children,
    className,
}: {
    icon: IconName;
    title: string;
    /** A few words beside the title, like "Nothing waiting". */
    status?: string;
    rowIcon?: IconName;
    /** A link or button on the right of the header. */
    action?: ReactNode;
    /** The row's first sentence, in ink, before the rest in the muted tone. */
    lead?: string;
    children: ReactNode;
    className?: string;
}) {
    return (
        <section
            aria-label={title}
            data-empty=""
            className={cx("overflow-hidden rounded-[14px] border border-line bg-card", className)}
        >
            <div className="flex min-h-[44px] items-center gap-2 px-4 py-2.5 text-[14px]">
                <span className="text-mute">
                    <Icon name={icon} size={15} />
                </span>
                <b className="font-semibold">{title}</b>
                {status ? <span className="text-mute">{status}</span> : null}
                {action ? <span className="ml-auto">{action}</span> : null}
            </div>
            <EmptyRow icon={rowIcon} className="border-t border-line">
                {lead ? <span className="text-ink">{lead}</span> : null}
                {lead ? " " : null}
                {children}
            </EmptyRow>
        </section>
    );
}

/** An empty list inside a card: a small icon tile and one line. */
export function EmptyRow({
    icon,
    children,
    className,
}: {
    icon: IconName;
    children: ReactNode;
    className?: string;
}) {
    return (
        <div
            className={cx(
                "flex items-center gap-3 px-4 py-3 text-[13.5px] leading-[1.5] text-mute",
                className,
            )}
        >
            <span
                aria-hidden="true"
                className="grid size-[26px] flex-none place-items-center rounded-lg bg-soft text-mute"
            >
                <Icon name={icon} size={14} />
            </span>
            <span>{children}</span>
        </div>
    );
}
