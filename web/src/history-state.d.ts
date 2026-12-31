import "@tanstack/react-router";

import type { AboutRef } from "@/lib/page-about";

// What a navigation hands to the page it opens, once: kept in the browser's history entry, not the address, so it
// survives a reload and Back, and a copied link or a bookmark does not carry it. What a page shows (its filters, the
// opened item) stays in the address.
declare module "@tanstack/react-router" {
  interface HistoryState {
    /** What a button asked of an AI edit already going, which it opened and sent nothing: prefilled in its field. */
    message?: string | undefined;
    /** The project just deleted, whose notice Home or New project shows until dismissed. */
    deletedProject?: string;
    /**
     * The entry before this one is what this detail opened from, at the same address: a list (the Inbox's `?item=`,
     * Home's Chats' `?key=`) or a run's page (`?step=`).
     */
    listBehind?: boolean;
    /** What a new chat is about, until its first message (`lib/page-about.ts`). */
    about?: AboutRef | undefined;
    /** This chat was opened over a page, the entry before it, on a narrow window: Back returns to it, and `about` is what it is about. */
    over?: { about?: AboutRef | undefined } | undefined;
    /** The project the switcher opened this page in: what it carried over that the project lacks falls back. */
    switchedTo?: string;
    /** How many dialogs, sheets and full-screen files cover the page at this entry (`lib/covers.ts`). */
    covers?: number;
  }
}
