import type { ChatQuestion, QuestionAnswer } from "@/lib/chat-questions";

// Where a person stands in what the agent asks (docs/spec/ui-chats.md, Questions), as data: the question shown, what
// was answered or skipped, and what was typed or checked and not yet answered. Looking at another question changes no
// answer; `useQuestions` holds one of these for the card.

export interface Walk {
  /** The question shown. */
  at: number;
  /** By question: its answer, empty when skipped; none while it is open. */
  given: readonly (QuestionAnswer | undefined)[];
  /** By question: the boxes checked of one that takes several options. */
  checked: readonly (string[] | undefined)[];
  /** By question: what the message field held when it was left. */
  typed: readonly (string | undefined)[];
  folded: boolean;
}

export const START: Walk = { at: 0, given: [], checked: [], typed: [], folded: false };

function put<T>(list: readonly (T | undefined)[], index: number, value: T | undefined) {
  const next = Array.from(
    { length: Math.max(list.length, index + 1) },
    (_, each): T | undefined => list[each],
  );
  next[index] = value;
  return next;
}

/** The boxes checked, or the option chosen, of the question shown. */
export function chosenOf(walk: Walk): string[] {
  return walk.given[walk.at]?.chosen ?? walk.checked[walk.at] ?? [];
}

/** The next question after the one shown that is neither answered nor skipped, which may be that one. */
export function nextOpen(walk: Walk, of: number): number | undefined {
  for (let step = 1; step <= of; step++) {
    const index = (walk.at + step) % of;
    if (!walk.given[index]) return index;
  }
  return undefined;
}

/** Show question `index`, leaving what the field holds (`words`) with the one shown; the field then holds its own. */
export function moveTo(walk: Walk, index: number, words: string): [Walk, string] {
  const typed = put(walk.typed, walk.at, words);
  return [{ ...walk, at: index, typed }, typed[index] ?? walk.given[index]?.words ?? ""];
}

/** The question shown answered with `chosen` and `words`; neither: skipped. */
export function withAnswer(
  walk: Walk,
  question: ChatQuestion,
  chosen: string[],
  words: string,
): Walk {
  const said = words.trim();
  return {
    ...walk,
    given: put(walk.given, walk.at, { question: question.text, chosen, words: said }),
    checked: put(walk.checked, walk.at, chosen),
    typed: put(walk.typed, walk.at, said),
  };
}

/** One box more, or one less, of a question that takes several: of one already answered, its answer changes too. */
export function toggled(walk: Walk, question: ChatQuestion, label: string): Walk {
  const chosen = chosenOf(walk);
  const labels = (question.options ?? [])
    .map((option) => option.label)
    .filter((each) => chosen.includes(each) !== (each === label));
  const answer = walk.given[walk.at];
  const changed =
    answer && (labels.length > 0 || answer.words) ? { ...answer, chosen: labels } : undefined;
  return {
    ...walk,
    checked: put(walk.checked, walk.at, labels),
    given: put(walk.given, walk.at, changed),
  };
}
