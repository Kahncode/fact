import type { KeyboardEvent } from "react";

// The one rule of Enter in a field of several lines (docs/spec/ui-chats.md, The composer): it submits, but Shift+Enter
// starts a new line. On a touch screen, whose keyboard has no Shift+Enter, Enter starts a new line and only the button
// submits. It follows the pointer, never the window's width: a small window on a laptop still submits.

const TOUCH_QUERY = "(pointer: coarse)";

function onTouch(): boolean {
  // jsdom has no `matchMedia`: a component test has a mouse unless it stubs one
  return typeof window.matchMedia === "function" && window.matchMedia(TOUCH_QUERY).matches;
}

/** Whether the key press submits its field: Enter alone, not while composing a character, with no touch screen. */
export function enterSubmits(event: KeyboardEvent<HTMLTextAreaElement>): boolean {
  return event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !onTouch();
}
