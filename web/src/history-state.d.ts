import "@tanstack/react-router";

// What a navigation hands to the page it opens, once: kept in the browser's history entry, not the address, so it
// survives a reload and Back, and a copied link or a bookmark does not carry it. What a page shows (its filters, the
// opened item) stays in the address.
declare module "@tanstack/react-router" {
  interface HistoryState {
    /** The first message an AI edit's chat opens with, prefilled (Fix with AI, the deprecation notice). */
    message?: string;
    /** The project just deleted, whose notice Home or New project shows until dismissed. */
    deletedProject?: string;
  }
}
