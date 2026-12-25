import { useState } from "react";

/**
 * The first value seen for `key`, kept as long as the component stays: what a page reads once, so a later read changes
 * nothing under the reader's eyes. A `stale` value is another key's, still on screen while this key's loads: what was
 * held for it stays, and nothing is stored.
 */
export function useFirst<T>(key: string, value: T | undefined, stale = false): T | undefined {
  const [held, setHeld] = useState({ key, value: stale ? undefined : value });
  if (stale) return held.value ?? value;
  if (value !== undefined && (held.key !== key || held.value === undefined)) {
    setHeld({ key, value });
    return value;
  }
  return held.key === key ? held.value : undefined;
}
