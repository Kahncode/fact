import { useState } from "react";

/**
 * The first value seen for `key`, kept as long as the component stays: what a page reads once, so a later read changes
 * nothing under the reader's eyes.
 */
export function useFirst<T>(key: string, value: T | undefined): T | undefined {
  const [held, setHeld] = useState({ key, value });
  if (value !== undefined && (held.key !== key || held.value === undefined)) {
    setHeld({ key, value });
    return value;
  }
  return held.key === key ? held.value : undefined;
}
