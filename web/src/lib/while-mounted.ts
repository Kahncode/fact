import { useContext, useEffect, useRef } from "react";

import { InPopupContext } from "@/lib/narrow";

/**
 * `callback`, called only while the calling component is mounted: for what an answer opens, so a person who left the
 * page while waiting for it is not pulled back. In the popup (`ChatPopup`), which closed only hides, it is always called.
 */
export function useWhileMounted<Args extends unknown[]>(
  callback: ((...args: Args) => void) | undefined,
): (...args: Args) => void {
  const mounted = useRef(false);
  const inPopup = useContext(InPopupContext);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  return (...args) => {
    if (mounted.current || inPopup) callback?.(...args);
  };
}
