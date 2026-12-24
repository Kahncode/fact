import "@tanstack/react-router";

// What a navigation hands to the page it opens, once: kept in the browser's history entry, not the address, so it
// survives a reload and Back, and a copied link or a bookmark does not carry it. What a page shows (its filters, the
// opened item) stays in the address.
declare module "@tanstack/react-router" {
  interface HistoryState {
    /**
     * The first message a chat opens with, prefilled: an AI edit's (Fix with AI, the deprecation notice), a new chat's
     * (the red default branch's Plan).
     */
    message?: string;
    /** The project just deleted, whose notice Home or New project shows until dismissed. */
    deletedProject?: string;
    /**
     * The entry before this one is what this detail opened from, at the same address: a list (the Inbox's `?item=`,
     * Home's Chats' `?key=`) or a run's page (`?step=`).
     */
    listBehind?: boolean;
  }
}
