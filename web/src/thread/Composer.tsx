/* The composer (plan 3.3): an auto-growing textarea, an attach button, the line saying what
   Parley may do on its own, and send. Suggestion chips sit above it when there are any. */

import { useLayoutEffect, useRef, type FormEvent, type KeyboardEvent } from "react";

import { shouldSubmit } from "@/lib/keys";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

type ComposerProps = {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (value: string) => void;
  placeholder?: string;
  /** The larger Today variant (d8 home prompt). */
  big?: boolean;
  /** "You approve every message before it sends", from the recruiter's rules. */
  autonomy?: string;
  chips?: string[];
  /** Attaching files arrives with the conversation (M2); until then the button is off. */
  canAttach?: boolean;
  onAttach?: () => void;
  busy?: boolean;
  label?: string;
};

const MAX_HEIGHT = 240;

export function Composer({
  value,
  onChange,
  onSubmit,
  placeholder = "Ask Parley or give an instruction",
  big = false,
  autonomy,
  chips = [],
  canAttach = false,
  onAttach,
  busy = false,
  label = "Message Parley",
}: ComposerProps) {
  const area = useRef<HTMLTextAreaElement>(null);
  const minHeight = big ? 52 : 26;

  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(MAX_HEIGHT, Math.max(minHeight, el.scrollHeight))}px`;
  }, [value, minHeight]);

  const empty = value.trim() === "";

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (empty || busy) return;
    onSubmit(value.trim());
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (shouldSubmit(event.nativeEvent)) {
      event.preventDefault();
      submit();
    }
  }

  const chipRow = chips.length ? (
    <div className={cx("flex flex-wrap gap-1.5", big ? "mt-3.5 justify-center" : "mb-2.5")}>
      {chips.map((chip) => (
        <button
          key={chip}
          type="button"
          onClick={() => {
            onChange(chip);
            area.current?.focus();
          }}
          className="cursor-pointer rounded-full border border-line bg-card px-3 py-[5px] text-[12.5px] text-mute hover:border-line2 hover:text-ink"
        >
          {chip}
        </button>
      ))}
    </div>
  ) : null;

  return (
    <div>
      {big ? null : chipRow}
      <form
        onSubmit={submit}
        className={cx(
          "border border-line2 bg-card shadow-comp",
          big ? "rounded-[18px] pt-4 pr-3.5 pb-2.5 pl-[18px]" : "rounded-2xl pt-3 pr-3 pb-2 pl-4",
        )}
      >
        <textarea
          ref={area}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          aria-label={label}
          rows={1}
          className={cx(
            "block w-full resize-none border-0 bg-transparent font-ui text-ink outline-none placeholder:text-faint",
            big ? "text-[16.5px] leading-[1.5]" : "text-[15px] leading-[1.5]",
          )}
          style={{ height: minHeight }}
        />
        <div className="mt-1.5 flex items-center gap-2">
          <button
            type="button"
            aria-label="Attach a file"
            title={canAttach ? "Attach a file" : "Attaching files isn't available yet"}
            disabled={!canAttach}
            onClick={onAttach}
            className="grid size-8 cursor-pointer place-items-center rounded-lg border-0 bg-transparent text-mute hover:bg-soft2 hover:text-ink disabled:cursor-default disabled:opacity-40 disabled:hover:bg-transparent"
          >
            <Icon name="plus" size={17} />
          </button>
          {autonomy ? (
            <span className="flex min-w-0 items-center gap-1.5 truncate text-xs text-faint">
              <i aria-hidden="true" className="size-1.5 flex-none rounded-full bg-good" />
              {autonomy}
            </span>
          ) : null}
          <button
            type="submit"
            aria-label="Send"
            disabled={empty || busy}
            className="ml-auto grid size-8 flex-none cursor-pointer place-items-center rounded-[10px] border-0 bg-pri text-pri-ink disabled:cursor-default disabled:opacity-40"
          >
            <Icon name="arrowUp" size={17} stroke={2.2} />
          </button>
        </div>
      </form>
      {big ? chipRow : null}
    </div>
  );
}
