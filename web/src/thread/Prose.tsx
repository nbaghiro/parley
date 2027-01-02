import { Fragment } from "react";

import { parseProse, type Span } from "./markup";

function Spans({ spans }: { spans: Span[] }) {
    return (
        <>
            {spans.map((s, i) =>
                s.bold ? (
                    <b key={i} className="font-semibold">
                        {s.text}
                    </b>
                ) : s.italic ? (
                    <i key={i}>{s.text}</i>
                ) : (
                    <Fragment key={i}>{s.text}</Fragment>
                ),
            )}
        </>
    );
}

/** Parley's prose: 17px Newsreader at 1.6 (product.md, Design system). */
export function Prose({ text, children }: { text: string; children?: React.ReactNode }) {
    const blocks = parseProse(text);
    return (
        <div className="prose-parley [&>*:last-child]:mb-0">
            {blocks.map((block, i) => {
                if (block.kind === "h") {
                    return (
                        <h2
                            key={i}
                            className="mt-0 mb-3 font-prose text-[30px] leading-[1.15] font-medium tracking-[-0.015em]"
                        >
                            <Spans spans={block.spans} />
                        </h2>
                    );
                }
                if (block.kind === "ul") {
                    return (
                        <ul key={i} className="mt-0 mb-2.5 pl-5">
                            {block.items.map((item, j) => (
                                <li key={j}>
                                    <Spans spans={item} />
                                </li>
                            ))}
                        </ul>
                    );
                }
                return (
                    <p key={i} className="mt-0 mb-2.5">
                        <Spans spans={block.spans} />
                    </p>
                );
            })}
            {children}
        </div>
    );
}
