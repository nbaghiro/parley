import { Icon } from "./Icon";
import { cx } from "./cx";

export function Checkbox({
    checked,
    onChange,
    label,
}: {
    checked: boolean;
    onChange: (next: boolean) => void;
    /** Read by screen readers; the box itself has no visible text. */
    label: string;
}) {
    return (
        <button
            type="button"
            role="checkbox"
            aria-checked={checked}
            aria-label={label}
            onClick={() => {
                onChange(!checked);
            }}
            className={cx(
                "grid size-[18px] flex-none cursor-pointer place-items-center rounded-[5px] border-[1.5px] p-0",
                checked
                    ? "border-pri bg-pri text-pri-ink"
                    : "border-line2 bg-card text-transparent",
            )}
        >
            <Icon name="check" size={12} stroke={3} />
        </button>
    );
}
