/* The top bar: a context chip saying what this page is about, and actions on the right. */

import { Fragment, type ReactNode } from "react";

import { needLabel } from "@/lib/format";
import { useShell } from "@/lib/shell";

import { IconButton } from "./Button";
import { Icon } from "./Icon";
import { MarkTile } from "./Mark";

interface TopBarProps {
    /** The chip's parts, joined with a middle dot. The first is shown in bold. */
    parts: ReactNode[];
    /** Things waiting on the recruiter, shown amber in the chip when above zero. */
    need?: number;
    actions?: ReactNode;
    /** Makes the chip a button that opens details (d2: "About this search"). */
    onChip?: () => void;
    chipExpanded?: boolean;
    chipLabel?: string;
}

export function TopBar({
    parts,
    need = 0,
    actions,
    onChip,
    chipExpanded = false,
    chipLabel,
}: TopBarProps) {
    const shell = useShell();
    return (
        <header className="app-top flex h-[52px] flex-none items-center gap-2.5 pr-4 pl-5 max-md:pl-2">
            {shell ? (
                <span className="hidden items-center gap-1 max-md:flex">
                    <IconButton label="Open menu" onClick={shell.openMenu}>
                        <Icon name="menu" />
                    </IconButton>
                    <MarkTile size={24} markSize={15} />
                </span>
            ) : null}
            <ChipFrame onChip={onChip} expanded={chipExpanded} label={chipLabel}>
                {parts.map((part, i) => (
                    <Fragment key={i}>
                        {i > 0 ? (
                            <span className="text-line2" aria-hidden="true">
                                ·
                            </span>
                        ) : null}
                        {i === 0 ? (
                            <b className="truncate font-semibold">{part}</b>
                        ) : (
                            <span className="whitespace-nowrap text-mute">{part}</span>
                        )}
                    </Fragment>
                ))}
                {need > 0 ? (
                    <>
                        <span className="text-line2" aria-hidden="true">
                            ·
                        </span>
                        <span className="rounded-full bg-hl px-2 text-[12.5px] font-medium whitespace-nowrap text-hl-ink">
                            {needLabel(need)}
                        </span>
                    </>
                ) : null}
                {onChip ? <Icon name="chevronDown" size={14} /> : null}
            </ChipFrame>
            <div className="ml-auto flex items-center gap-1.5">{actions}</div>
        </header>
    );
}

const CHIP =
    "app-chip inline-flex max-w-[70%] min-w-0 items-center gap-2 rounded-lg border px-2.5 py-[5px] text-[13.5px] max-md:max-w-[60%]";

function ChipFrame({
    onChip,
    expanded,
    label,
    children,
}: {
    onChip?: () => void;
    expanded: boolean;
    label?: string;
    children: ReactNode;
}) {
    if (!onChip) return <div className={`${CHIP} border-transparent`}>{children}</div>;
    return (
        <button
            type="button"
            onClick={onChip}
            aria-expanded={expanded}
            title={label}
            className={`${CHIP} cursor-pointer bg-transparent text-left text-ink hover:border-line hover:bg-soft ${expanded ? "border-line bg-soft" : "border-transparent"}`}
        >
            {children}
        </button>
    );
}
