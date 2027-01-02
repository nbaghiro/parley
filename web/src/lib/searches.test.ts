import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { SearchSummary } from "@/lib/api/endpoints";
import { must } from "@/test/helpers";

import { needsOf, reloadSearches, resetSearches, useSearches } from "./searches";

beforeEach(resetSearches);

describe("searches store", () => {
    it("loads once and shares the list", async () => {
        const load = vi.fn(() =>
            Promise.resolve([
                {
                    id: "s1",
                    title: "Backend",
                    status: "running" as const,
                    needs: 2,
                    status_line: "",
                },
            ]),
        );
        await act(() => reloadSearches(load));
        const { result } = renderHook(() => useSearches());
        expect(result.current.status).toBe("ready");
        expect(result.current.searches).toHaveLength(1);
        expect(load).toHaveBeenCalledTimes(1);
    });

    it("keeps the last list when a reload fails", async () => {
        await act(() =>
            reloadSearches(() =>
                Promise.resolve([
                    { id: "s1", title: "A", status: "draft" as const, needs: 0, status_line: "" },
                ]),
            ),
        );
        await act(() => reloadSearches(() => Promise.reject(new Error("down"))));
        const { result } = renderHook(() => useSearches());
        await waitFor(() => {
            expect(result.current.status).toBe("failed");
        });
        expect(result.current.searches).toHaveLength(1);
    });

    it("takes the Needs you total from the API, which counts what has no search", async () => {
        const searches = [
            { id: "s1", title: "A", status: "running" as const, needs: 2, status_line: "" },
        ];
        await act(() =>
            reloadSearches(
                () => Promise.resolve(searches),
                () => Promise.resolve(3),
            ),
        );
        const { result } = renderHook(() => useSearches());
        expect(result.current.needs).toBe(3);
        expect(needsOf(result.current)).toBe(3);
    });

    it("falls back to the searches' counts when the total can't be loaded", async () => {
        const searches = [
            { id: "s1", title: "A", status: "running" as const, needs: 2, status_line: "" },
        ];
        await act(() =>
            reloadSearches(
                () => Promise.resolve(searches),
                () => Promise.reject(new Error("down")),
            ),
        );
        const { result } = renderHook(() => useSearches());
        expect(result.current.status).toBe("ready");
        expect(needsOf(result.current)).toBe(2);
    });

    it("drops a load that was still on its way when the account signed out", async () => {
        let answer: ((rows: SearchSummary[]) => void) | undefined;
        const pending = reloadSearches(
            () =>
                new Promise<SearchSummary[]>((resolve) => {
                    answer = resolve;
                }),
            () => Promise.resolve(1),
        );
        const { result } = renderHook(() => useSearches());
        act(() => {
            resetSearches();
        });
        await act(async () => {
            must(answer)([
                {
                    id: "s1",
                    title: "The last account's search",
                    status: "running",
                    needs: 1,
                    status_line: "",
                },
            ]);
            await pending;
        });
        expect(result.current.searches).toEqual([]);
        expect(result.current.status).toBe("loading");
    });
});
