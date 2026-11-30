import cronstrue from "cronstrue";

/** The cron in plain English ("At 03:00, only on Monday"), or null when cronstrue cannot read it. */
export function describeCron(cron: string): string | null {
  try {
    return cronstrue.toString(cron, { use24HourTimeFormat: true });
  } catch {
    return null;
  }
}
