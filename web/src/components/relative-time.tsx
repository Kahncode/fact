import { useEffect, useState } from "react";

import { apiDate, formatExact, formatRelative } from "@/lib/format";

const TICK_MS = 30_000;

/** "5 minutes ago", with the exact local time on hover; it keeps itself current while shown. */
export function RelativeTime({ value }: { value: string | Date }) {
  const date = typeof value === "string" ? apiDate(value) : value;
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => {
      setNow(new Date());
    }, TICK_MS);
    return () => {
      clearInterval(timer);
    };
  }, []);
  return (
    <time dateTime={date.toISOString()} title={formatExact(date)}>
      {formatRelative(date, now)}
    </time>
  );
}
