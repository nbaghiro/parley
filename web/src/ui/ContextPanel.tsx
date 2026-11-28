/* The context slide-over (plan 3.2: 384px from the right, d2's .ctx): details on demand beside
   the conversation. On a phone it covers the page instead. Escape closes it. */

import { useEffect, useId, type ReactNode } from "react";

import { IconButton } from "./Button";
import { Icon } from "./Icon";

export function ContextPanel({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const headingId = useId();
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.defaultPrevented) onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <aside
      aria-labelledby={headingId}
      className="h-full w-panel flex-none overflow-auto border-l border-line bg-card px-[22px] pt-4 pb-7 max-lg:absolute max-lg:inset-y-0 max-lg:right-0 max-lg:z-30 max-lg:shadow-pop max-sm:w-full"
    >
      <div className="mb-1.5 flex items-center justify-between">
        <h2 id={headingId} className="m-0 text-[15px] font-semibold">
          {title}
        </h2>
        <IconButton label="Close details" onClick={onClose}>
          <Icon name="x" size={16} />
        </IconButton>
      </div>
      {children}
    </aside>
  );
}

/** One titled block in the panel, with who owns it on the right. */
export function PanelSection({ title, owner, children }: { title: string; owner?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="border-t border-line py-4 first-of-type:border-t-0">
      <h3 className="m-0 mb-2.5 flex items-center gap-1.5 text-[12.5px] font-medium text-faint">
        {title}
        {owner ? <span className="ml-auto inline-flex items-center gap-1 text-[11.5px] text-mute">{owner}</span> : null}
      </h3>
      {children}
    </section>
  );
}
