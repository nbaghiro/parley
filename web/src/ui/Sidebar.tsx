/* The Focus sidebar (d2-parley-focus.html): logo, New search, Today, Needs you, the searches,
   then Ground rules, Settings and the recruiter at the foot. Collapses to 60px of icons. */

import type { ReactNode } from "react";

import type { SearchSummary } from "@/lib/api/endpoints";
import type { RouteName } from "@/lib/router";

import { Avatar } from "./Avatar";
import { IconButton } from "./Button";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";
import { Link } from "./Link";
import { MarkTile } from "./Mark";
import { cx } from "./cx";

type SidebarProps = {
  current: { name: RouteName; id?: string };
  collapsed: boolean;
  onToggle: () => void;
  searches: SearchSummary[];
  searchesStatus: "loading" | "ready" | "failed";
  needs: number;
  user: { name: string; email: string };
  onSignOut: () => void;
  /** Called after any link is followed, so the phone drawer can close. */
  onNavigate?: () => void;
};

function Item({
  to,
  icon,
  label,
  right,
  on,
  collapsed,
  className,
  onNavigate,
  waiting = 0,
}: {
  to: string;
  icon?: ReactNode;
  label: string;
  right?: ReactNode;
  on: boolean;
  collapsed: boolean;
  className?: string;
  onNavigate?: () => void;
  /** Collapsed, the count can't show, so an amber dot and the label say something's waiting. */
  waiting?: number;
}) {
  const full = collapsed && waiting > 0 ? `${label}, ${waiting} waiting` : label;
  return (
    <Link
      to={to}
      title={collapsed ? full : undefined}
      aria-current={on ? "page" : undefined}
      onClick={onNavigate}
      className={cx(
        "flex w-full items-center gap-2.5 rounded-lg px-2 py-[7px] text-left text-[13.5px] whitespace-nowrap no-underline",
        on ? "bg-soft2 font-medium text-ink" : "text-mute hover:bg-soft2 hover:text-ink",
        collapsed && "justify-center px-2 py-2",
        className,
      )}
    >
      {collapsed && waiting > 0 ? (
        <span className="relative inline-flex">
          {icon}
          <span aria-hidden="true" data-testid="waiting-dot" className="absolute -top-0.5 -right-1 size-[7px] rounded-full border border-side bg-hl-ink" />
        </span>
      ) : (
        icon
      )}
      {collapsed ? <span className="sr-only">{full}</span> : <span className="flex-1 overflow-hidden text-ellipsis">{label}</span>}
      {collapsed ? null : right}
    </Link>
  );
}

function Count({ n, hot = false }: { n: number; hot?: boolean }) {
  if (n <= 0) return null;
  return <span className={cx("font-mono text-xs font-medium", hot ? "text-hl-ink" : "text-faint")}>{n}</span>;
}

export function Sidebar({
  current,
  collapsed,
  onToggle,
  searches,
  searchesStatus,
  needs,
  user,
  onSignOut,
  onNavigate,
}: SidebarProps) {
  const at = (name: RouteName) => current.name === name;
  return (
    <aside
      aria-label="Sidebar"
      className="flex h-full flex-col overflow-hidden border-r border-line bg-side px-2.5 py-3"
    >
      <div className={cx("flex items-center gap-[9px] px-1.5 pt-1 pb-3.5", collapsed && "flex-col gap-3")}>
        <Link to="/" aria-label="Today" className={cx("flex items-center gap-[9px] rounded-lg", collapsed && "flex-col")}>
          <MarkTile />
          {collapsed ? null : <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>}
        </Link>
        <IconButton
          label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          onClick={onToggle}
          className={cx(!collapsed && "ml-auto", "max-md:hidden")}
        >
          <Icon name="sidebar" size={15} />
        </IconButton>
      </div>

      <Item
        to="/new"
        icon={<Icon name="plus" />}
        label="New search"
        right={<Kbd>N</Kbd>}
        on={at("new")}
        collapsed={collapsed}
        onNavigate={onNavigate}
        className="mb-2 border border-line2 bg-card text-ink hover:border-faint hover:bg-card"
      />
      <Item to="/" icon={<Icon name="home" />} label="Today" on={at("today")} collapsed={collapsed} onNavigate={onNavigate} />
      <Item
        to="/needs"
        icon={<Icon name="inbox" />}
        label="Needs you"
        right={<Count n={needs} hot />}
        waiting={needs}
        on={at("needs")}
        collapsed={collapsed}
        onNavigate={onNavigate}
      />

      {collapsed ? (
        <div className="flex-1" />
      ) : (
        <>
          <div className="px-2 pt-4 pb-1.5 text-xs text-faint">Searches</div>
          <nav aria-label="Searches" className="flex-1 overflow-auto">
            {searches.map((s) => (
              <Item
                key={s.id}
                to={`/searches/${encodeURIComponent(s.id)}`}
                icon={
                  <span
                    aria-hidden="true"
                    className={cx("size-1.5 flex-none rounded-full", s.status === "live" ? "bg-good" : "bg-line2")}
                  />
                }
                label={s.title}
                right={<Count n={s.needs} hot={current.name === "search" && current.id === s.id} />}
                on={current.name === "search" && current.id === s.id}
                collapsed={false}
                onNavigate={onNavigate}
                className="py-1.5"
              />
            ))}
            {searchesStatus === "ready" && searches.length === 0 ? (
              <p className="m-0 px-2 py-1.5 text-[12.5px] leading-[1.45] text-faint">
                No searches yet. Start one with New search.
              </p>
            ) : null}
            {searchesStatus === "failed" ? (
              <p className="m-0 px-2 py-1.5 text-[12.5px] leading-[1.45] text-faint">
                Searches couldn't be loaded. Reload the page to try again.
              </p>
            ) : null}
          </nav>
        </>
      )}

      <div className="flex flex-col gap-0.5 border-t border-line pt-2">
        <Item
          to="/rules"
          icon={<Icon name="shield" />}
          label="Ground rules"
          on={at("rules")}
          collapsed={collapsed}
          onNavigate={onNavigate}
        />
        <Item
          to="/settings"
          icon={<Icon name="settings" />}
          label="Settings"
          on={at("settings")}
          collapsed={collapsed}
          onNavigate={onNavigate}
        />
        <div className={cx("flex items-center gap-2.5 px-2 py-1.5", collapsed && "flex-col")}>
          <Avatar name={user.name || user.email} seed={user.email} size="sm" />
          {collapsed ? null : (
            <div className="min-w-0 flex-1">
              <b className="block truncate text-[13px] font-medium">{user.name}</b>
              <small className="block truncate text-xs text-faint">{user.email}</small>
            </div>
          )}
          <IconButton label="Sign out" onClick={onSignOut} className="size-7">
            <Icon name="logout" size={14} />
          </IconButton>
        </div>
      </div>
    </aside>
  );
}
