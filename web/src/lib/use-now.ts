import { useEffect, useState } from "react";

/** The current time, updated every `tickMs`, so running durations count up. */
export function useNow(tickMs = 1_000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => {
      setNow(new Date());
    }, tickMs);
    return () => {
      clearInterval(timer);
    };
  }, [tickMs]);
  return now;
}
