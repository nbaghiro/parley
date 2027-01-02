/* The needs card (product.md, Cards; d2's morning brief): a count and one line each for what's
   waiting, with Start review and an Open per line. It takes the amber edge while anything waits.
   Both buttons go to Needs you; the web never posts `open` (see needs.ts). */

import type { CardOf } from "@/lib/api/conversation";
import { navigate } from "@/lib/router";
import { Button } from "@/ui/Button";
import { Card, CardHeader } from "@/ui/Card";
import { Icon } from "@/ui/Icon";

import { itemsLabel, needsHref, toNeedsData } from "./needs";

export function NeedsCard({ card }: { card: CardOf<"needs"> }) {
    const needs = toNeedsData(card);
    const waiting = needs.total > 0;

    return (
        <Card need={waiting} label="Needs you" data-card="needs">
            <CardHeader
                need={waiting}
                icon={<Icon name="inbox" size={15} />}
                title="Needs you"
                sub={itemsLabel(needs.total)}
                right={
                    waiting ? (
                        <Button
                            variant="primary"
                            size="sm"
                            onClick={() => {
                                navigate("/needs");
                            }}
                        >
                            Start review
                        </Button>
                    ) : null
                }
            />
            {!waiting ? (
                <div className="flex items-center gap-3 border-t border-line px-4 py-3 text-[13.5px] text-mute">
                    <span className="grid size-[26px] flex-none place-items-center rounded-lg bg-soft text-mute">
                        <Icon name="check" size={14} />
                    </span>
                    Nothing needs you right now. People to approve, drafts and replies will show
                    here.
                </div>
            ) : needs.lines.length === 0 ? (
                <div className="border-t border-line px-4 py-3 text-[13.5px] text-mute">
                    {needs.total === 1 ? "One thing is" : `${String(needs.total)} things are`}{" "}
                    waiting on Needs you.
                </div>
            ) : (
                <ul className="m-0 flex list-none flex-col p-0">
                    {needs.lines.map((line) => (
                        <li
                            key={line.key}
                            data-need-line={line.key}
                            className="grid grid-cols-[40px_minmax(0,1fr)_auto] items-center gap-2.5 border-t border-line py-2.5 pr-3 pl-4"
                        >
                            <span className="font-prose text-[20px] font-medium tabular-nums">
                                {line.count}
                            </span>
                            <div className="min-w-0 font-medium">
                                {line.label}
                                {line.detail ? (
                                    <small className="block truncate text-[12.5px] font-normal text-mute">
                                        {line.detail}
                                    </small>
                                ) : null}
                            </div>
                            <Button
                                variant="ghost"
                                size="sm"
                                aria-label={`Open ${line.label}`}
                                onClick={() => {
                                    navigate(needsHref(line.tab));
                                }}
                            >
                                Open
                                <Icon name="chevronRight" size={14} />
                            </Button>
                        </li>
                    ))}
                </ul>
            )}
        </Card>
    );
}
