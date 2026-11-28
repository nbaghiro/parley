/* The card frame every thread card sits in (plan 5): header, body rows and a footer. The `need`
   variant gets the amber edge and header, used only for things waiting on the recruiter. */

import type { HTMLAttributes, ReactNode, Ref } from "react";

import { cx } from "./cx";

export function Card({
  need = false,
  label,
  className,
  children,
  ref,
  ...rest
}: { need?: boolean; label?: string; className?: string; children: ReactNode; ref?: Ref<HTMLElement> } & Omit<HTMLAttributes<HTMLElement>, "className" | "children">) {
  return (
    <section
      ref={ref}
      aria-label={label}
      {...rest}
      className={cx(
        "mt-3.5 overflow-hidden rounded-[14px] border bg-card",
        need ? "border-hl-line" : "border-line",
        className,
      )}
      data-need={need || undefined}
    >
      {children}
    </section>
  );
}

export function CardHeader({
  icon,
  title,
  sub,
  right,
  need = false,
}: {
  icon?: ReactNode;
  title: ReactNode;
  sub?: ReactNode;
  right?: ReactNode;
  need?: boolean;
}) {
  return (
    <header
      className={cx(
        "flex items-center gap-2 px-4 py-[11px] text-[13.5px] text-mute",
        need && "bg-hl",
        "[&_svg]:text-faint",
      )}
    >
      {icon}
      <b className="font-semibold text-ink">{title}</b>
      {sub ? <span>{sub}</span> : null}
      {right ? <span className="ml-auto flex items-center gap-1.5">{right}</span> : null}
    </header>
  );
}

export function CardBody({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cx("px-4 pt-1 pb-4", className)}>{children}</div>;
}

export function CardRow({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cx("border-t border-line px-4 py-[11px] first:border-t-0", className)}>{children}</div>;
}

export function CardFooter({ note, children }: { note?: ReactNode; children?: ReactNode }) {
  return (
    <footer className="flex items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
      <span className="mr-auto text-[12.5px] text-faint">{note}</span>
      {children}
    </footer>
  );
}
