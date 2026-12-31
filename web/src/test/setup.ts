import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { EventSource } from "eventsource";
import { afterAll, afterEach } from "vitest";

import { server } from "@/test/server";

// How long `findBy` and `waitFor` wait before they give up: only to catch a hang, as a passing test never waits it out.
// Far above a file's first render on a loaded machine (the default 1 s measured the load).
configure({ asyncUtilTimeout: 10_000 });
// jsdom has no EventSource; this one reads the stream through `fetch`, so MSW's `sse` handlers answer it.
globalThis.EventSource = EventSource;
// jsdom has no scrolling; the router restores the scroll position on each navigation.
window.scrollTo = () => undefined;
// jsdom has no object URLs, which a picture the person just attached is drawn from.
URL.createObjectURL = () => "blob:test";
URL.revokeObjectURL = () => undefined;
// jsdom has no ResizeObserver, which React Flow (the run graph) watches its pane with; nothing resizes in a test.
globalThis.ResizeObserver = class {
  observe() {
    return undefined;
  }
  unobserve() {
    return undefined;
  }
  disconnect() {
    return undefined;
  }
};

// The app formats dates in the browser's locale; tests pin one so they read the same on any machine.
const BrowserDateTimeFormat = Intl.DateTimeFormat;
Intl.DateTimeFormat = class extends BrowserDateTimeFormat {
  constructor(locales?: Intl.LocalesArgument, options?: Intl.DateTimeFormatOptions) {
    super(locales ?? "en-US", options);
  }
} as typeof Intl.DateTimeFormat;

// Listen before the test file is imported, not in `beforeAll`: the API client keeps the `fetch` it finds when
// its module loads, so MSW must have patched it by then. A request no handler answers is a test bug.
server.listen({ onUnhandledFrame: "error" });
afterEach(() => {
  cleanup();
  server.resetHandlers();
  sessionStorage.clear(); // the tab's chat over the page
});
afterAll(() => {
  server.close();
});
// jsdom does not lay out, so it cannot scroll an element into view either.
Element.prototype.scrollIntoView = () => undefined;
