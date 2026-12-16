import { api } from "@/api/client";
import { freezeClock } from "@/lib/clock";
import { apiDate } from "@/lib/format";

// Whether this UI is the demo (docs/spec/20-site.md, The demo): a static snapshot of one project, read only, served by
// `python -m fact.api.demo`, which names the project and the snapshot's moment in `GET /api/v1/version`'s `demo`.
// The root route asks once before the first page (`loadDemo`): in the demo the clock is frozen at that moment, `/`
// and `/login` open the project, and its pages show the demo's banner instead of the public view's.

export interface Demo {
  project: string;
  now: Date;
}

let asked: Promise<Demo | null> | undefined;
let known: Demo | null = null;

async function read(): Promise<Demo | null> {
  try {
    const { data, response } = await api.GET("/api/v1/version");
    if (!response.ok || !data) {
      asked = undefined; // the API did not answer: ask again at the next page
      return null;
    }
    known = data.demo ? { project: data.demo.project, now: apiDate(data.demo.now) } : null;
    freezeClock(known?.now);
    return known;
  } catch {
    asked = undefined;
    return null;
  }
}

/** Ask the API once whether it serves the demo, freezing the clock when it does. */
export function loadDemo(): Promise<Demo | null> {
  asked ??= read();
  return asked;
}

/** The demo this UI serves, once `loadDemo` answered; null outside the demo. */
export function currentDemo(): Demo | null {
  return known;
}

/** Forget what the API answered and let the clock run (tests). */
export function forgetDemo(): void {
  asked = undefined;
  known = null;
  freezeClock(undefined);
}
