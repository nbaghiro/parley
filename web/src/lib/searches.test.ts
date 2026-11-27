import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { reloadSearches, resetSearches, useSearches } from "./searches";

beforeEach(resetSearches);

describe("searches store", () => {
  it("loads once and shares the list", async () => {
    const load = vi.fn(() => Promise.resolve([{ id: "s1", title: "Backend", status: "live" as const, needs: 2 }]));
    await act(() => reloadSearches(load));
    const { result } = renderHook(() => useSearches());
    expect(result.current.status).toBe("ready");
    expect(result.current.searches).toHaveLength(1);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("keeps the last list when a reload fails", async () => {
    await act(() => reloadSearches(() => Promise.resolve([{ id: "s1", title: "A", status: "draft" as const, needs: 0 }])));
    await act(() => reloadSearches(() => Promise.reject(new Error("down"))));
    const { result } = renderHook(() => useSearches());
    await waitFor(() => expect(result.current.status).toBe("failed"));
    expect(result.current.searches).toHaveLength(1);
  });
});
