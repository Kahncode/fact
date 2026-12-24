import { useLayoutEffect, useRef } from "react";

/**
 * On a narrow window an item opens in the list's place (`detail`, its id): it opens at its top, and the list comes back
 * where it was. The returned function notes where the list stands, called as a row opens.
 */
export function useListScroll(detail: number | undefined): () => void {
  const list = useRef<number>(undefined);
  useLayoutEffect(() => {
    if (detail !== undefined) window.scrollTo(0, 0);
    else if (list.current !== undefined) window.scrollTo(0, list.current);
  }, [detail]);
  return () => {
    list.current = window.scrollY;
  };
}
