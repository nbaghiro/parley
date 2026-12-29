import type { AnchorHTMLAttributes, MouseEvent } from "react";

import { navigate } from "@/lib/router";

type LinkProps = AnchorHTMLAttributes<HTMLAnchorElement> & { to: string };

/** An anchor that routes in place on a plain click and behaves normally with modifier keys. */
export function Link({ to, onClick, ...rest }: LinkProps) {
    function handle(event: MouseEvent<HTMLAnchorElement>) {
        onClick?.(event);
        if (event.defaultPrevented || event.button !== 0) return;
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        navigate(to);
    }
    return <a href={to} onClick={handle} {...rest} />;
}
