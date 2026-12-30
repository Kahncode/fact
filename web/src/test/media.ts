import { onTestFinished, vi } from "vitest";

/** Stand in for `window.matchMedia`, which jsdom lacks: only `queries` match, until the test ends. */
export function stubMedia(...queries: string[]) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: queries.includes(query),
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
}
