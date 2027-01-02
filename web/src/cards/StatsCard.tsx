/* The stats card (product.md, Cards; d2's pipeline card and the morning brief's table): the funnel
   as bars, the reply rate in the header, and replies per day over the last 12 days. The
   recruiter-wide card adds a row per search that opens it. No actions. */

import type { CardOf } from "@/lib/api/conversation";
import { navigate } from "@/lib/router";
import { Card, CardHeader } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { Pill } from "@/ui/Pill";
import { Spark } from "@/ui/Spark";

import { STATUS_LABELS } from "./plan";
import { barWidth, funnelRows, isEmpty, trendLabel, trendOf, TREND_DAYS } from "./stats";

export function StatsCard({ card: stats }: { card: CardOf<"stats"> }) {
    const funnel = funnelRows(stats.funnel);
    const trend = trendOf(stats.trend);
    const first = funnel[0]?.count ?? 0;
    const empty = isEmpty(stats);

    return (
        <Card label="Pipeline" data-card="stats">
            <CardHeader
                icon={<Icon name="chart" size={15} />}
                title="Pipeline"
                sub={stats.title || undefined}
                right={
                    stats.reply_rate !== null ? <Pill>{stats.reply_rate}% reply rate</Pill> : null
                }
            />
            {empty ? (
                <p className="m-0 border-t border-line px-4 py-3 text-[13.5px] text-mute">
                    Nothing to count yet. The numbers start once people are sourced.
                </p>
            ) : (
                <>
                    <div className="px-4 pt-1.5 pb-3.5">
                        <ul
                            className="m-0 flex list-none flex-col gap-[7px] p-0"
                            aria-label="Funnel"
                        >
                            {funnel.map((row, i) => (
                                <li
                                    key={row.key}
                                    data-funnel={row.key}
                                    className="grid grid-cols-[90px_minmax(0,1fr)_44px] items-center gap-3 text-[13px] text-mute"
                                >
                                    <span>{row.label}</span>
                                    <span
                                        className="h-2 overflow-hidden rounded bg-soft"
                                        aria-hidden="true"
                                    >
                                        <i
                                            className="block h-full rounded bg-acc"
                                            style={{
                                                width: `${String(barWidth(row.count, first))}%`,
                                                opacity: Math.max(0.28, 1 - i * 0.12),
                                            }}
                                        />
                                    </span>
                                    <span className="text-right font-mono text-[13px] font-medium text-ink">
                                        {row.count.toLocaleString("en-US")}
                                    </span>
                                </li>
                            ))}
                        </ul>
                        <div className="mt-3 flex items-center justify-between gap-3 text-[12.5px] text-mute">
                            <span>Replies per day, last {TREND_DAYS} days</span>
                            <Spark
                                values={trend}
                                width={90}
                                height={22}
                                label={trendLabel(trend)}
                            />
                        </div>
                    </div>
                    {stats.searches.length > 0 ? (
                        <div className="overflow-x-auto border-t border-line">
                            <table className="w-full border-collapse text-[13px]">
                                <thead>
                                    <tr className="text-faint">
                                        <th className="border-b border-line px-2.5 py-2 pl-4 text-left font-medium whitespace-nowrap">
                                            Search
                                        </th>
                                        <th className="border-b border-line px-2.5 py-2 text-right font-medium whitespace-nowrap">
                                            Qualified
                                        </th>
                                        <th className="border-b border-line px-2.5 py-2 text-right font-medium whitespace-nowrap">
                                            Contacted
                                        </th>
                                        <th className="border-b border-line px-2.5 py-2 text-right font-medium whitespace-nowrap">
                                            Replied
                                        </th>
                                        <th className="border-b border-line px-2.5 py-2 text-right font-medium whitespace-nowrap">
                                            Reply rate
                                        </th>
                                        <th className="border-b border-line px-2.5 py-2 pr-4 text-right font-medium whitespace-nowrap">
                                            Trend
                                        </th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {stats.searches.map((s) => {
                                        const href = `/searches/${encodeURIComponent(s.search_id)}`;
                                        const sTrend = trendOf(s.trend);
                                        return (
                                            <tr
                                                key={s.search_id}
                                                className="cursor-pointer hover:bg-soft"
                                                onClick={() => {
                                                    navigate(href);
                                                }}
                                            >
                                                <td className="border-b border-line px-2.5 py-[9px] pl-4">
                                                    <a
                                                        href={href}
                                                        onClick={(e) => {
                                                            if (
                                                                e.metaKey ||
                                                                e.ctrlKey ||
                                                                e.shiftKey ||
                                                                e.altKey
                                                            ) {
                                                                e.stopPropagation();
                                                                return;
                                                            }
                                                            e.preventDefault();
                                                        }}
                                                        className="text-ink no-underline hover:underline"
                                                    >
                                                        {s.title}
                                                    </a>
                                                    {s.status !== "running" ? (
                                                        <span className="ml-1.5">
                                                            <Pill>{STATUS_LABELS[s.status]}</Pill>
                                                        </span>
                                                    ) : null}
                                                </td>
                                                <td className="border-b border-line px-2.5 py-[9px] text-right font-mono">
                                                    {s.funnel.qualified}
                                                </td>
                                                <td className="border-b border-line px-2.5 py-[9px] text-right font-mono">
                                                    {s.funnel.contacted}
                                                </td>
                                                <td className="border-b border-line px-2.5 py-[9px] text-right font-mono">
                                                    {s.funnel.replied}
                                                </td>
                                                <td className="border-b border-line px-2.5 py-[9px] text-right font-mono">
                                                    {s.reply_rate === null
                                                        ? "–"
                                                        : `${String(s.reply_rate)}%`}
                                                </td>
                                                <td className="border-b border-line px-2.5 py-[9px] pr-4 text-right">
                                                    <span className="inline-block align-middle">
                                                        <Spark
                                                            values={sTrend}
                                                            width={56}
                                                            height={16}
                                                            label={trendLabel(sTrend)}
                                                        />
                                                    </span>
                                                </td>
                                            </tr>
                                        );
                                    })}
                                </tbody>
                            </table>
                        </div>
                    ) : null}
                </>
            )}
        </Card>
    );
}
