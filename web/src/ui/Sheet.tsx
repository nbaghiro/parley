/* The candidate sheet (product.md, Design system: 560px from the right, d2's .sheet): a modal panel
   over the thread with a scrim behind it. Radix's dialog keeps focus inside; it has no trigger to
   give focus back to, so `onClosed` does that. Escape and a click on the scrim close it. On a phone
   it covers the page. */

import type { ReactNode } from "react";
import { Dialog } from "radix-ui";

export function Sheet({
    title,
    onClose,
    onClosed,
    children,
}: {
    title: string;
    onClose: () => void;
    /** Runs once the sheet has gone, to put focus back where it was. */
    onClosed: () => void;
    children: ReactNode;
}) {
    return (
        <Dialog.Root
            open
            onOpenChange={(open) => {
                if (!open) onClose();
            }}
        >
            <Dialog.Portal>
                <Dialog.Overlay
                    className="fixed inset-0 z-40 bg-[rgba(20,20,18,.28)]"
                    data-testid="sheet-scrim"
                />
                <Dialog.Content
                    aria-describedby={undefined}
                    onCloseAutoFocus={(event) => {
                        event.preventDefault();
                        onClosed();
                    }}
                    onEscapeKeyDown={(event) => {
                        // Handled here so the panel or menu behind the sheet doesn't close on the same key.
                        event.preventDefault();
                        // Something inside that uses Escape itself (a draft being edited) keeps the sheet open.
                        const target = event.target instanceof Element ? event.target : null;
                        if (target?.closest("[data-own-escape]")) return;
                        onClose();
                    }}
                    className="fixed top-2.5 right-2.5 bottom-2.5 z-50 flex w-sheet max-w-[calc(100vw-20px)] flex-col overflow-hidden rounded-2xl border border-line bg-card text-ink shadow-pop outline-none max-sm:inset-0 max-sm:w-full max-sm:max-w-none max-sm:rounded-none"
                >
                    <Dialog.Title className="sr-only">{title}</Dialog.Title>
                    {children}
                </Dialog.Content>
            </Dialog.Portal>
        </Dialog.Root>
    );
}
