import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Upload } from "@/lib/api/conversation";

import { useAttachments } from "./attachments";

function upload(file: File): Promise<Upload> {
    return Promise.resolve({
        key: `k-${file.name}`,
        name: file.name,
        content_type: "text/plain",
        pages: null,
        size: file.size,
        text: "",
    });
}

const files = (...names: string[]) => names.map((n) => new File(["x"], n, { type: "text/plain" }));

describe("attachments", () => {
    it("never holds more than five files once a refused send puts its files back", async () => {
        const { result } = renderHook(() => useAttachments(upload));
        act(() => {
            result.current.add(files("1.txt", "2.txt", "3.txt", "4.txt", "5.txt"));
        });
        await waitFor(() => {
            expect(result.current.ready).toHaveLength(5);
        });
        let putBack: () => void = () => undefined;
        act(() => {
            putBack = result.current.take();
        });
        act(() => {
            result.current.add(files("6.txt", "7.txt"));
        });
        await waitFor(() => {
            expect(result.current.ready).toHaveLength(2);
        });
        act(() => {
            putBack();
        });

        expect(result.current.ready.map((u) => u.name)).toEqual([
            "1.txt",
            "2.txt",
            "3.txt",
            "4.txt",
            "5.txt",
        ]);
        const refused = result.current.items.filter((a) => a.status === "failed");
        expect(refused.map((a) => a.name)).toEqual(["6.txt", "7.txt"]);
        expect(refused[0]?.status === "failed" && refused[0].error).toBe(
            "6.txt wasn't attached. A message takes up to five files.",
        );
    });
});
