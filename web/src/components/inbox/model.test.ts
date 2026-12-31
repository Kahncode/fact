import { expect, test } from "vitest";

import { askOf } from "@/components/inbox/model";
import { notification } from "@/test/fixtures";

test("a row says what its item needs", () => {
  expect(askOf(notification({ body: "Is the plan right?" }))).toBe("Is the plan right?");
  expect(askOf(notification({ body: "" }))).toBe("waits for you");
  expect(
    askOf(
      notification({
        notification_type: "prs_ready",
        link: "https://github.com/o/r/pull/230",
        body: "",
      }),
    ),
  ).toBe("PR #230 waits for your review");
  expect(
    askOf(notification({ notification_type: "run_failed", body: "checks failed\nmore" })),
  ).toBe("checks failed");
  expect(
    askOf(
      notification({
        notification_type: "task_held",
        held_reason: "3 failed runs in a row",
        body: "**Needs you.**",
      }),
    ),
  ).toBe("3 failed runs in a row");
  // sent before the reason was recorded: its body says it
  expect(
    askOf(notification({ notification_type: "task_held", body: "The last run failed." })),
  ).toBe("The last run failed.");
});
