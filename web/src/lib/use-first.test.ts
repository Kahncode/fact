import { renderHook } from "@testing-library/react";
import { expect, test } from "vitest";

import { useFirst } from "@/lib/use-first";

test("the last key's value, still on screen while the next one loads, is not held for the next", () => {
  const { result, rerender } = renderHook(({ key, value, stale }) => useFirst(key, value, stale), {
    initialProps: { key: "v1", value: "moves of v1", stale: false },
  });

  rerender({ key: "v2", value: "moves of v1", stale: true });
  expect(result.current).toBe("moves of v1");
  rerender({ key: "v2", value: "moves of v2", stale: false });
  expect(result.current).toBe("moves of v2");
  rerender({ key: "v2", value: "read again", stale: false });
  expect(result.current).toBe("moves of v2");
});
