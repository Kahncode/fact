// The page widths (`@/components/page`): `wide` fills the window, `narrow` stays centred.

export type PageWidth = "wide" | "narrow";

export const PAGE_CLASSES: Record<PageWidth, string> = {
  wide: "w-full px-4 sm:px-6 xl:px-8",
  narrow: "mx-auto w-full max-w-4xl px-4 sm:px-6",
};
