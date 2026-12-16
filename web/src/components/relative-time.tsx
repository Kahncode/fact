import { useEffect, useState } from "react";

import { now } from "@/lib/clock";

import { apiDate, formatExact, formatRelative } from "@/lib/format";
import { Tooltip } from "@/components/ui/tooltip";

const TICK_MS = 30_000;

/** "5 minutes ago", with the exact local time on hover; it keeps itself current while shown. */
export function RelativeTime({ value }: { value: string | Date }) {
  const date = typeof value === "string" ? apiDate(value) : value;
  const [current, setCurrent] = useState(() => now());
  useEffect(() => {
    const timer = setInterval(() => {
      setCurrent(now());
    }, TICK_MS);
    return () => {
      clearInterval(timer);
    };
  }, []);
  return (
    <Tooltip content={formatExact(date)}>
      <time dateTime={date.toISOString()}>{formatRelative(date, current)}</time>
    </Tooltip>
  );
}
