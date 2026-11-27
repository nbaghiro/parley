/* The Parley mark: two speech forms meeting; the overlap is the agreement. */

type MarkProps = {
  size?: number;
  /** Fill for the two forms. */
  fg?: string;
  /** Fill for the overlap. */
  hl?: string;
};

export function Mark({ size = 22, fg = "currentColor", hl = "var(--hl)" }: MarkProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <path
        d="M4 6.5A4.5 4.5 0 0 1 8.5 2h9A4.5 4.5 0 0 1 22 6.5v7a4.5 4.5 0 0 1-4.5 4.5H10l-5 4v-4.4A4.5 4.5 0 0 1 4 13.5z"
        fill={fg}
      />
      <path
        d="M28 16.5a4.5 4.5 0 0 0-4.5-4.5h-9a4.5 4.5 0 0 0-4.5 4.5v7a4.5 4.5 0 0 0 4.5 4.5H22l5 4v-4.4a4.5 4.5 0 0 0 1-2.6z"
        fill={fg}
        opacity=".55"
      />
      <path d="M14.5 12H22v1.5a4.5 4.5 0 0 1-4.5 4.5H10v-1.5a4.5 4.5 0 0 1 4.5-4.5z" fill={hl} />
    </svg>
  );
}

/** The mark on its near-black tile, as it sits beside "Parley" in the sidebar and on messages. */
export function MarkTile({ size = 26, markSize = 16 }: { size?: number; markSize?: number }) {
  return (
    <span
      className="grid flex-none place-items-center bg-pri text-pri-ink"
      style={{ width: size, height: size, borderRadius: Math.round(size * 0.31) }}
    >
      <Mark size={markSize} fg="var(--pri-ink)" hl="var(--pri)" />
    </span>
  );
}
