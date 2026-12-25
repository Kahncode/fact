/** Whether a key press is typing into a field, which page shortcuts leave alone; nobody types into a checkbox. */
export function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    !(target instanceof HTMLInputElement && ["checkbox", "radio"].includes(target.type)) &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}
