/* New search (product.md, A search over its life, step 1): paste a job description or attach it,
   and Parley replies with a plan in the new search's thread. Sending creates the draft search and
   opens its thread, which sends the message there. */

import { useEffect, useRef, useState } from "react";

import { describeError } from "@/lib/api/http";
import { startSearch } from "@/lib/pending";
import { autonomyLine } from "@/lib/rules";
import { useMe } from "@/lib/session";
import { useAttachments } from "@/thread/attachments";
import { Composer } from "@/thread/Composer";
import { FormNote } from "@/ui/Field";
import { TopBar } from "@/ui/TopBar";

export function NewSearch() {
    const me = useMe();
    const [draft, setDraft] = useState("");
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const attachments = useAttachments();
    const composer = useRef<HTMLTextAreaElement>(null);

    useEffect(() => {
        composer.current?.focus();
    }, []);

    async function submit(body: string) {
        setBusy(true);
        setError(null);
        try {
            await startSearch({ body, files: attachments.ready });
        } catch (e) {
            setError(describeError(e, "The search couldn't be created. Try again."));
            setBusy(false);
        }
    }

    return (
        <>
            <TopBar parts={["New search"]} />
            <div className="flex-1 overflow-auto">
                <div className="mx-auto max-w-column px-6 pt-[12vh] pb-24 max-md:px-4 max-md:pt-8">
                    <h1 className="m-0 text-center font-prose text-[44px] leading-[1.1] font-normal tracking-[-0.02em] max-md:text-[34px]">
                        New search
                    </h1>
                    <p className="mx-auto mt-3 mb-[26px] max-w-[52ch] text-center text-[15px] leading-[1.55] text-mute">
                        Paste the job description or attach the PDF. Parley reads it and replies
                        with a plan you can change before anything runs.
                    </p>
                    {error ? (
                        <div className="mb-3">
                            <FormNote>{error}</FormNote>
                        </div>
                    ) : null}
                    <Composer
                        ref={composer}
                        big
                        value={draft}
                        onChange={(v) => {
                            setDraft(v);
                            if (error) setError(null);
                        }}
                        onSubmit={(v) => {
                            submit(v).catch(() => undefined);
                        }}
                        placeholder="Paste a job description, or describe the role"
                        autonomy={autonomyLine(me.rules.autonomy)}
                        onAttach={attachments.add}
                        attachments={attachments.items}
                        onRemoveAttachment={attachments.remove}
                        busy={busy}
                        label="Job description"
                    />
                    <p className="mt-3 mb-0 text-center text-[12.5px] text-faint">
                        A PDF, .txt or .md file, or a .csv of people, up to 10 MB each. Enter sends,
                        Shift+Enter adds a line.
                    </p>
                </div>
            </div>
        </>
    );
}
