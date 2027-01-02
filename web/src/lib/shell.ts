import { createContext, useContext } from "react";

/** What the shell offers the screens inside it: opening the sidebar drawer on a phone. */
interface ShellApi {
    openMenu: () => void;
}

export const ShellContext = createContext<ShellApi | null>(null);

export function useShell(): ShellApi | null {
    return useContext(ShellContext);
}
