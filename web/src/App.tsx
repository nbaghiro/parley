/* The Focus shell (d2-parley-focus.html): a 232px sidebar and one 720px column, centered. */

import { MarkTile } from "@/ui/Mark";
import { ThemeSwitch } from "@/ui/ThemeSwitch";
import { Home } from "@/screens/Home";

export function App() {
  return (
    <div className="grid h-screen grid-cols-[232px_minmax(0,1fr)] overflow-hidden max-md:grid-cols-[minmax(0,1fr)]">
      <aside className="flex flex-col overflow-hidden border-r border-line bg-side px-2.5 py-3 max-md:hidden">
        <div className="flex items-center gap-[9px] px-1.5 pt-1 pb-3.5">
          <MarkTile />
          <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>
        </div>
        <div className="flex-1" />
      </aside>

      <main className="relative flex flex-col overflow-hidden bg-bg">
        <header className="flex h-[52px] flex-none items-center gap-2.5 pr-4 pl-5">
          <span className="hidden items-center gap-[9px] max-md:flex">
            <MarkTile size={24} markSize={15} />
            <b className="text-[15px] font-semibold">Parley</b>
          </span>
          <div className="ml-auto flex items-center gap-1.5">
            <ThemeSwitch />
          </div>
        </header>
        <div className="flex-1 overflow-auto">
          <Home />
        </div>
      </main>
    </div>
  );
}
