import { THEME_PREFERENCES, useTheme, type ThemePreference } from "./theme";

const LABELS: Record<ThemePreference, string> = {
    light: "Light",
    dark: "Dark",
    system: "System",
};

export function ThemeSwitch() {
    const { preference, setPreference } = useTheme();
    return (
        <div
            role="group"
            aria-label="Theme"
            className="inline-flex items-center gap-0.5 rounded-[9px] border border-line bg-soft p-0.5"
        >
            {THEME_PREFERENCES.map((option) => {
                const on = option === preference;
                return (
                    <button
                        key={option}
                        type="button"
                        aria-pressed={on}
                        onClick={() => {
                            setPreference(option);
                        }}
                        className={
                            "cursor-pointer rounded-[7px] border-0 px-2.5 py-1 text-[12.5px] font-medium " +
                            (on
                                ? "bg-card text-ink shadow-[0_1px_2px_rgba(0,0,0,.06)]"
                                : "bg-transparent text-mute hover:text-ink")
                        }
                    >
                        {LABELS[option]}
                    </button>
                );
            })}
        </div>
    );
}
