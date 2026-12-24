import { act } from "@testing-library/react";
import { onTestFinished, vi } from "vitest";

/** Stand in for the browser's IntersectionObserver; the function returned scrolls every watched element into view. */
export function stubScrolling(): () => void {
  const seen = new Map<Element, IntersectionObserverCallback>();
  class Observer {
    readonly #callback: IntersectionObserverCallback;
    constructor(callback: IntersectionObserverCallback) {
      this.#callback = callback;
    }
    observe(element: Element) {
      seen.set(element, this.#callback);
    }
    disconnect() {
      for (const [element, callback] of seen) if (callback === this.#callback) seen.delete(element);
    }
  }
  vi.stubGlobal("IntersectionObserver", Observer);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  return () => {
    act(() => {
      for (const callback of [...seen.values()]) {
        callback(
          [{ isIntersecting: true } as IntersectionObserverEntry],
          {} as IntersectionObserver,
        );
      }
    });
  };
}
