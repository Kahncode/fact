// A text field's limit (docs/web/design/DESIGN.md, Components: Field, Limit): the API's longest text for it, from
// `LIMITS` (`@/api/limits`, generated from `api/openapi.json`'s `maxLength`), never a number typed in the UI.

/** Its counter shows from this share of a field's limit on (DESIGN.md, Components: Field, Limit). */
const NEAR = 0.9;

/** A field's value and its limit: past it the field is invalid and its form's submit is off until it is shortened. */
export interface Limit {
  value: string;
  max: number;
}

/** Whether the API would refuse `value` as longer than `max` (422): the action waits until it is shortened. */
export function overLimit(value: string, max: number): boolean {
  return value.length > max;
}

/** Whether the counter shows: near the limit or past it. */
export function nearLimit({ value, max }: Limit): boolean {
  return value.length >= max * NEAR;
}
