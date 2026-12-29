import { sparkPoints } from "@/lib/spark";

export function Spark({
    values,
    width = 70,
    height = 22,
    label,
}: {
    values: number[];
    width?: number;
    height?: number;
    label?: string;
}) {
    return (
        <svg
            width={width}
            height={height}
            viewBox={`0 0 ${String(width)} ${String(height)}`}
            role={label ? "img" : undefined}
            aria-label={label}
            aria-hidden={label ? undefined : true}
        >
            <polyline
                points={sparkPoints(values, width, height)}
                fill="none"
                stroke="var(--acc)"
                strokeWidth={1.5}
                strokeLinejoin="round"
                strokeLinecap="round"
            />
        </svg>
    );
}
