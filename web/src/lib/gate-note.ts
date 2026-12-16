import { LIMITS } from "@/api/limits";
import { overLimit } from "@/lib/limits";

// A gate's answer (its note): the same limit wherever it is answered, its card and the Inbox's keys.

/** The longest answer the API takes (`GateAnswerIn.note`): past it Approve and Decline wait until it is shortened. */
export const GATE_NOTE_MAX = LIMITS.GateAnswerIn.note;

/** Whether `note` is past the API's limit, so neither decision may be sent. */
export function noteTooLong(note: string): boolean {
  return overLimit(note, GATE_NOTE_MAX);
}
