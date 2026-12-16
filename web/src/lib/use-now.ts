import { useEffect, useState } from "react";

import { now } from "@/lib/clock";

/** The current time (`lib/clock.ts`), updated every `tickMs`, so running durations count up. */
export function useNow(tickMs = 1_000) {
  const [current, setCurrent] = useState(() => now());
  useEffect(() => {
    const timer = setInterval(() => {
      setCurrent(now());
    }, tickMs);
    return () => {
      clearInterval(timer);
    };
  }, [tickMs]);
  return current;
}
