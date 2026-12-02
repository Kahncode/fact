import { parseRunsSearch } from "@/lib/runs-search";

/** A link's path and its search as the Runs page reads it back: what an Insights count opens. */
export function drillOf(link: HTMLElement): Record<string, unknown> {
  const url = new URL(link.getAttribute("href") ?? "", "http://localhost");
  const raw = Object.fromEntries(
    [...url.searchParams].map(([key, value]) => {
      try {
        return [key, JSON.parse(value) as unknown];
      } catch {
        return [key, value];
      }
    }),
  );
  return { path: url.pathname, ...parseRunsSearch(raw) };
}
