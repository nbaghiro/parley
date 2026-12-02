/* A dev-only switcher for the polish trials: a brand colour, craft details and motion, applied to
   the real app as attributes on <html> (polish.css). The choice is remembered in localStorage. */

import { useEffect, useState } from "react";

import "./polish.css";

type Choice = { colour: "" | "ink" | "clay" | "plum"; craft: boolean; motion: boolean };

const KEY = "parley.dev.polish";

function load(): Choice {
  try {
    const raw = JSON.parse(window.localStorage.getItem(KEY) ?? "{}") as Partial<Choice>;
    return { colour: raw.colour ?? "", craft: raw.craft ?? false, motion: raw.motion ?? false };
  } catch {
    return { colour: "", craft: false, motion: false };
  }
}

function apply(c: Choice) {
  const root = document.documentElement;
  if (c.colour) root.dataset.colour = c.colour;
  else delete root.dataset.colour;
  if (c.craft) root.dataset.craft = "";
  else delete root.dataset.craft;
  if (c.motion) root.dataset.motion = "";
  else delete root.dataset.motion;
}

const btn = (on: boolean) =>
  `cursor-pointer rounded-full border-0 px-2.5 py-1 text-[12px] font-medium ${on ? "bg-[#1b1b1a] text-white" : "bg-transparent text-[#6b6b68] hover:text-[#1b1b1a]"}`;

export function Polish() {
  const [c, setC] = useState<Choice>(load);
  const [open, setOpen] = useState(true);

  useEffect(() => {
    apply(c);
    try {
      window.localStorage.setItem(KEY, JSON.stringify(c));
    } catch {
      // Storage unavailable: the choice lasts until reload.
    }
  }, [c]);

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="fixed bottom-4 left-4 z-[70] cursor-pointer rounded-full border border-[#dededa] bg-white px-3 py-1.5 text-[12px] text-[#6b6b68] shadow-md"
      >
        Polish
      </button>
    );
  }
  return (
    <div className="fixed bottom-4 left-4 z-[70] flex flex-wrap items-center gap-1 rounded-full border border-[#dededa] bg-white/95 p-1 font-ui text-[12px] text-[#1b1b1a] shadow-md backdrop-blur">
      <span className="px-2 text-[#9a9a96]">Colour</span>
      {(["", "ink", "clay", "plum"] as const).map((k) => (
        <button
          key={k || "off"}
          type="button"
          className={btn(c.colour === k)}
          onClick={() => setC({ ...c, colour: k })}
        >
          {k ? k[0]!.toUpperCase() + k.slice(1) : "Off"}
        </button>
      ))}
      <span className="mx-1 h-4 w-px bg-[#e9e9e6]" />
      <button type="button" className={btn(c.craft)} onClick={() => setC({ ...c, craft: !c.craft })}>
        Craft
      </button>
      <button type="button" className={btn(c.motion)} onClick={() => setC({ ...c, motion: !c.motion })}>
        Motion
      </button>
      <button type="button" aria-label="Hide" className={btn(false)} onClick={() => setOpen(false)}>
        ×
      </button>
    </div>
  );
}
