// The UI's now, in one place (docs/spec/20-site.md, The demo: a frozen clock). Outside the demo it is the system's
// clock; the demo's snapshot freezes it at its moment (`freezeClock`, from `GET /api/v1/version`'s `demo`, read by
// `lib/demo.ts`), so every relative time, open duration and "last N days" range reads as it did then. Anything that
// shows a time, a duration or a range from now reads `now()`, never `new Date()` (timers and throttles may use
// `Date.now()`, which is no time shown); the API keeps its own in `fact.core.clock`.

let frozenAt: Date | undefined;

/** The current time, or the moment the clock is frozen at (a new `Date` each call: callers may change it). */
export function now(): Date {
  return frozenAt ? new Date(frozenAt.getTime()) : new Date();
}

/** Freeze the clock at `at`, or let it run again with `undefined`. */
export function freezeClock(at: Date | undefined): void {
  frozenAt = at ? new Date(at.getTime()) : undefined;
}
