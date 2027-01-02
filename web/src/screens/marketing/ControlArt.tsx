/* Small product snippets for the home page's four "Decisions stay with you" controls: each one
   shows the part of Parley the control describes, drawn like the app. Decorative only; the
   control's title and text carry the meaning. Sample people only. */

import type { ReactNode } from "react";

import { Avatar } from "@/ui/Avatar";
import { Icon } from "@/ui/Icon";

import { Gmail, LinkedIn, ParleyData } from "./SourceLogos";

function Panel({ children }: { children: ReactNode }) {
    return (
        <div
            aria-hidden="true"
            className="ca-panel mb-6 grid h-[148px] place-items-center overflow-hidden rounded-[14px] border border-line bg-side px-5"
        >
            <div className="w-full max-w-[340px]">{children}</div>
        </div>
    );
}

const CARD = "rounded-[11px] border border-line bg-card shadow-[0_1px_2px_rgba(0,0,0,.04)]";

function Approval() {
    return (
        <Panel>
            <div className={`${CARD} ca-lift p-3`}>
                <div className="mb-1.5 flex items-center justify-between text-[12px]">
                    <b className="font-semibold">To Maya Okafor</b>
                    <span className="rounded-full border border-hl-line bg-hl px-2 py-px text-[11px] text-hl-ink">
                        Waiting for you
                    </span>
                </div>
                <p className="m-0 mb-3 truncate font-prose text-[13.5px] text-mute">
                    Hi Maya, your work on the ledger migration at Northwind…
                </p>
                <div className="flex justify-end gap-1.5">
                    <span className="rounded-md border border-line2 px-2.5 py-1 text-[11.5px]">
                        Edit
                    </span>
                    <span className="ca-press inline-flex items-center gap-1 rounded-md bg-pri px-2.5 py-1 text-[11.5px] font-medium text-pri-ink">
                        <Icon name="check" size={12} stroke={2.2} />
                        Approve and send
                    </span>
                </div>
            </div>
        </Panel>
    );
}

function Mailbox() {
    return (
        <Panel>
            <div className={`${CARD} ca-lift p-3`}>
                <div className="mb-3 flex items-center gap-2 text-[12.5px]">
                    <span className="size-4">
                        <Gmail />
                    </span>
                    <span className="font-medium">From your Gmail</span>
                    <span className="ml-auto font-mono text-[11px] text-mute">
                        sam@northwind.com
                    </span>
                </div>
                <div className="mb-3 flex items-center gap-2 text-[12.5px]">
                    <span className="size-4">
                        <LinkedIn />
                    </span>
                    <span className="font-medium">Sent by you on LinkedIn</span>
                    <span className="ml-auto font-mono text-[11px] text-mute">Sam Patel</span>
                </div>
                <div className="mb-1 flex justify-between text-[11.5px] text-mute">
                    <span>Sent today</span>
                    <span className="font-mono text-ink">18 of 30</span>
                </div>
                <div className="mb-2.5 h-[5px] overflow-hidden rounded-full bg-soft2">
                    <i className="ca-meter block h-full w-[60%] rounded-full bg-ink" />
                </div>
                <div className="flex items-center gap-1.5 text-[11.5px] text-mute">
                    <Icon name="clock" size={13} />
                    Quiet hours <span className="font-mono text-ink">18:30 to 08:30</span>
                </div>
            </div>
        </Panel>
    );
}

function Sources() {
    const rows = [
        { name: "Daniel Reyes", logo: <LinkedIn />, source: "Recruiter export" },
        { name: "Priya Natarajan", logo: <ParleyData />, source: "Our people data" },
    ];
    return (
        <Panel>
            <div className={`${CARD} ca-lift divide-y divide-line`}>
                {rows.map((r) => (
                    <div key={r.name} className="flex items-center gap-2.5 px-3 py-2 text-[12.5px]">
                        <Avatar name={r.name} />
                        <span className="font-medium">{r.name}</span>
                        <span className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-line px-2 py-0.5 text-[11px] text-mute">
                            <span className="size-3.5">{r.logo}</span>
                            {r.source}
                        </span>
                    </div>
                ))}
                <div className="flex items-center gap-2.5 px-3 py-2 text-[12.5px] text-faint">
                    <span className="grid size-7 place-items-center rounded-full border border-dashed border-line2 text-[10.5px]">
                        JL
                    </span>
                    <span className="line-through">Jordan Lee</span>
                    <span className="ml-auto text-[11px]">Opted out, never contacted</span>
                </div>
            </div>
        </Panel>
    );
}

function Handoff() {
    return (
        <Panel>
            <div className="grid gap-2">
                <div className="flex items-end gap-2">
                    <Avatar name="Daniel Reyes" />
                    <div
                        className={`${CARD} ca-lift rounded-bl-[4px] px-3 py-2 text-[12.5px] leading-[1.45]`}
                    >
                        Sounds interesting. What's the salary range before I take a call?
                    </div>
                </div>
                <div className="ca-handoff flex items-center gap-2 self-end justify-self-end rounded-full border border-line2 bg-card px-2.5 py-1 text-[11.5px]">
                    <span className="text-hl-ink">
                        <Icon name="handoff" size={12} />
                    </span>
                    Asked about pay
                    <span className="text-faint">·</span>
                    <b className="font-semibold">Handed to you</b>
                </div>
            </div>
        </Panel>
    );
}

const ART: Record<string, () => ReactNode> = {
    Approval,
    "Your accounts": Mailbox,
    "Where people came from": Sources,
    "Hand-offs": Handoff,
};

export function ControlArt({ title }: { title: string }) {
    const Art = ART[title];
    return Art ? <Art /> : null;
}
