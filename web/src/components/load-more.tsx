import { useEffect, useRef } from "react";

import { Loading } from "@/components/states";
import { Button } from "@/components/ui/button";

/** What a paged list says of its next page (an infinite query). */
export interface Pages {
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  fetchNextPage: () => unknown;
}

/** Calls `onVisible` whenever the returned element scrolls into view. */
function useWhenVisible(onVisible: () => void) {
  const target = useRef<HTMLDivElement>(null);
  const latest = useRef(onVisible);
  useEffect(() => {
    latest.current = onVisible;
  });
  useEffect(() => {
    const element = target.current;
    if (!element || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) latest.current();
      },
      { rootMargin: "400px" },
    );
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);
  return target;
}

/** A paged list's end: it loads the next page as it scrolls into view, or on its button. */
export function LoadMore({ pages }: { pages: Pages }) {
  const more = () => {
    if (pages.hasNextPage && !pages.isFetchingNextPage) void pages.fetchNextPage();
  };
  const end = useWhenVisible(more);
  return (
    <div ref={end} className="flex justify-center">
      {pages.isFetchingNextPage && <Loading label="Loading more…" />}
      {pages.hasNextPage && !pages.isFetchingNextPage && (
        <Button variant="secondary" size="sm" onClick={more}>
          Load more
        </Button>
      )}
    </div>
  );
}
