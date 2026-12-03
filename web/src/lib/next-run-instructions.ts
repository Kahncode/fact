// The limit on instructions for the next run (docs/spec/05-domain-model.md, Instructions).

/** The longest text the API takes (`NOTE_MAX_CHARS`, as a gate's note): longer is refused, never cut (no `maxLength`). */
export const INSTRUCTIONS_MAX_CHARS = 4000;

/** Whether the API would refuse `text` as too long: the action waits until it is shortened. */
export function tooLong(text: string): boolean {
  return text.length > INSTRUCTIONS_MAX_CHARS;
}
