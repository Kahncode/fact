import { QueryObserver } from "@tanstack/react-query";
import { expect, test } from "vitest";

import { createQueryClient } from "@/lib/query-client";

test.each(["answers", "fails"] as const)(
  "what changes while a query is first read shows, though that read %s from before the change",
  async (ending) => {
    const client = createQueryClient();
    let end: (() => void) | undefined;
    const ended = new Promise<void>((resolve) => {
      end = resolve;
    });
    let reads = 0;
    const observer = new QueryObserver(client, {
      queryKey: ["runs", "detail", "r1"],
      queryFn: async () => {
        reads += 1;
        if (reads > 1) return "after";
        await ended;
        if (ending === "fails") throw new Error("no session yet");
        return "before";
      },
      retry: false,
    });
    observer.subscribe(() => undefined);

    const sent = client.invalidateQueries({ queryKey: ["runs"] }); // a Send's
    void client.invalidateQueries({ queryKey: ["runs"] }); // a hint's
    end?.();
    await sent;

    expect(observer.getCurrentResult().data).toBe("after");
    expect(reads).toBe(2); // once more, however many changes
  },
);
