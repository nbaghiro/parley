/** SVG polyline points for an inline trend, scaled to the largest value with 2px of padding. */
export function sparkPoints(values: readonly number[], width: number, height: number): string {
    if (values.length === 0) return "";
    const max = Math.max(...values, 1);
    const step = values.length > 1 ? width / (values.length - 1) : 0;
    return values
        .map(
            (v, i) =>
                `${(i * step).toFixed(1)},${(height - 2 - (Math.max(0, v) / max) * (height - 4)).toFixed(1)}`,
        )
        .join(" ");
}
