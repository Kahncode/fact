// The page widths (`@/components/page`), both centered: `wide` (1280 px, room for two panes) and `narrow`.

export type PageWidth = "wide" | "narrow";

export const PAGE_CLASSES: Record<PageWidth, string> = {
  wide: "mx-auto w-full max-w-7xl px-4 sm:px-6",
  narrow: "mx-auto w-full max-w-4xl px-4 sm:px-6",
};
