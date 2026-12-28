import { useEffect, useState } from "react";

/** The current time updated every `tickMs`, so running durations count up. */
export function useNow(tickMs = 1_000) {
  const [current, setCurrent] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => {
      setCurrent(new Date());
    }, tickMs);
    return () => {
      clearInterval(timer);
    };
  }, [tickMs]);
  return current;
}
