import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach } from "vitest";

import { server } from "@/test/server";

// Listen before the test file is imported, not in `beforeAll`: the API client keeps the `fetch` it finds when
// its module loads, so MSW must have patched it by then. A request no handler answers is a test bug.
server.listen({ onUnhandledFrame: "error" });
afterEach(() => {
  cleanup();
  server.resetHandlers();
});
afterAll(() => {
  server.close();
});
