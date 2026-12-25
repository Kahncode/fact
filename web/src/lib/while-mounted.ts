import { useEffect, useRef } from "react";

/**
 * `callback`, called only while the calling component is mounted: for what an answer opens, so a person who left the
 * page while waiting for it is not pulled back.
 */
export function useWhileMounted<Args extends unknown[]>(
  callback: ((...args: Args) => void) | undefined,
): (...args: Args) => void {
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  return (...args) => {
    if (mounted.current) callback?.(...args);
  };
}
