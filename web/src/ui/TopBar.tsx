/* The top bar: a context chip saying what this page is about, and actions on the right. */

import { Fragment, type ReactNode } from "react";

import { needLabel } from "@/lib/format";
import { useShell } from "@/lib/shell";

import { IconButton } from "./Button";
import { Icon } from "./Icon";
import { MarkTile } from "./Mark";

type TopBarProps = {
  /** The chip's parts, joined with a middle dot. The first is shown in bold. */
  parts: ReactNode[];
  /** Things waiting on the recruiter, shown amber in the chip when above zero. */
  need?: number;
  actions?: ReactNode;
};

export function TopBar({ parts, need = 0, actions }: TopBarProps) {
  const shell = useShell();
  return (
    <header className="flex h-[52px] flex-none items-center gap-2.5 pr-4 pl-5 max-md:pl-2">
      {shell ? (
        <span className="hidden items-center gap-1 max-md:flex">
          <IconButton label="Open menu" onClick={shell.openMenu}>
            <Icon name="menu" />
          </IconButton>
          <MarkTile size={24} markSize={15} />
        </span>
      ) : null}
      <div className="inline-flex max-w-[70%] items-center gap-2 rounded-lg border border-transparent px-2.5 py-[5px] text-[13.5px]">
        {parts.map((part, i) => (
          <Fragment key={i}>
            {i > 0 ? <span className="text-line2" aria-hidden="true">·</span> : null}
            {i === 0 ? (
              <b className="truncate font-semibold">{part}</b>
            ) : (
              <span className="whitespace-nowrap text-mute">{part}</span>
            )}
          </Fragment>
        ))}
        {need > 0 ? (
          <>
            <span className="text-line2" aria-hidden="true">·</span>
            <span className="rounded-full bg-hl px-2 text-[12.5px] font-medium whitespace-nowrap text-hl-ink">
              {needLabel(need)}
            </span>
          </>
        ) : null}
      </div>
      <div className="ml-auto flex items-center gap-1.5">{actions}</div>
    </header>
  );
}
