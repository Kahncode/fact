import { useEffect, useRef, useState } from "react";

import { everyRecommendation, type ChatQuestion, type QuestionAnswer } from "@/lib/chat-questions";
import {
  chosenOf,
  moveTo,
  nextOpen,
  START,
  toggled,
  withAnswer,
  type Walk,
} from "@/lib/question-walk";

// The person's way through what the agent asks (docs/spec/ui-chats.md, Questions): one question at a time, which the
// arrows only look through, and the card folded to one line. Once every question has an answer or was skipped, they are
// all sent. The words in the message field belong to the question shown: they go with the option picked, come back when
// it is looked at again, or when the answers are refused.

/** What a composer needs to ask: the open questions, and what sends their answers. */
export interface Asking {
  questions: readonly ChatQuestion[];
  /** An ended chat's conversation is being read: `questions` may lack what it holds, so nothing is sent without them. */
  reading?: boolean;
  /** The answers are being sent, or were: the card is hidden, its answers kept in case they are refused. */
  sent: boolean;
  /** The last send was refused: the words that went with it come back to the field. */
  refused: boolean;
  onAnswer: (answers: QuestionAnswer[]) => void;
}

/** The words the field held when the answers went: a refused send puts them back, before any typed since. */
function useWordsBack(asking: Asking | undefined, words: string, setWords: (text: string) => void) {
  const went = useRef<{ questions: readonly ChatQuestion[]; words: string }>(undefined);
  const wasSent = useRef(false);
  const sent = asking?.sent ?? false;
  const refused = asking?.refused ?? false;
  const questions = asking?.questions;
  useEffect(() => {
    // once the card returns with the same questions
    if (wasSent.current && !sent) {
      const back = went.current;
      went.current = undefined;
      if (refused && back?.words && back.questions === questions) {
        setWords([back.words, words].filter(Boolean).join("\n"));
      }
    }
    wasSent.current = sent;
  });
  /** Keep the words going with the answers to `questions`. */
  return (kept: string) => {
    if (questions) went.current = { questions, words: kept };
  };
}

/** Where the person stands, started over when the agent asks something else. */
function useWalk(questions: readonly ChatQuestion[] | undefined) {
  const [asked, setAsked] = useState(questions);
  const [walk, setWalk] = useState<Walk>(START);
  if (asked !== questions) {
    // the same questions read again are the same list
    setAsked(questions);
    setWalk(START);
  }
  return [asked === questions ? walk : undefined, setWalk] as const;
}

/** The card as its hook holds it, with what moving through it changes. */
interface Card {
  questions: readonly ChatQuestion[];
  question: ChatQuestion;
  walk: Walk;
  setWalk: (walk: Walk) => void;
  words: string;
  setWords: (text: string) => void;
  send: (all: QuestionAnswer[], said: string) => void;
}

/** Looking at another question, which answers nothing. */
function show({ setWalk, words, setWords }: Card, from: Walk, index: number) {
  const [moved, held] = moveTo(from, index, words);
  setWalk(moved);
  setWords(held);
}

/** Answer the question shown, then show the next open one, or send them all when none is left. */
function answer(card: Card, picked: string[], said: string) {
  const { questions, question, walk, send } = card;
  const next = withAnswer(walk, question, picked, said);
  const open = nextOpen(next, questions.length);
  if (open !== undefined) {
    // what was answered, not the field, stays with the question left
    show({ ...card, words: next.typed[next.at] ?? "" }, next, open);
    return;
  }
  card.setWalk(next);
  const all = questions.flatMap((_, index) => next.given[index] ?? []);
  send(all, next.given[next.at]?.words ?? "");
}

/** No question but the one shown is still open: answering it sends them all. */
function isLast({ questions, walk }: Card) {
  return questions.every((_, index) => index === walk.at || walk.given[index]);
}

/**
 * The composer's Send: what the field holds answers. With an empty field, attached files (`filed`) answer the last
 * question; else it shows the next open question and sends nothing.
 */
function submit(card: Card, filed: boolean) {
  const { questions, question, walk, words } = card;
  const said = words.trim();
  if (said) {
    // an answer looked at again keeps its option while its words are not changed
    const kept = walk.given[walk.at];
    const chosen = question.several ? chosenOf(walk) : kept?.words === said ? kept.chosen : [];
    answer(card, chosen, said);
    return;
  }
  if (filed && isLast(card)) {
    answer(card, chosenOf(walk), "");
    return;
  }
  const open = nextOpen(walk, questions.length);
  if (open !== undefined) show(card, { ...walk, folded: false }, open);
}

/** Every question answered with its recommendation, the words going with the one shown; none when one has none. */
function takeEvery({ questions, walk, setWalk, words, send }: Card) {
  const every = everyRecommendation(questions);
  if (!every) return undefined;
  return () => {
    const said = words.trim();
    const all = every.map((each, index) => (index === walk.at ? { ...each, words: said } : each));
    const checked = all.map((each) => each.chosen);
    setWalk({ ...walk, given: all, checked, typed: all.map((each) => each.words) });
    send(all, said);
  };
}

/** What the card shows of where the person stands. */
function shown(card: Card) {
  const { questions, question, walk, words } = card;
  const open = nextOpen(walk, questions.length);
  return {
    question,
    at: walk.at,
    of: questions.length,
    chosen: chosenOf(walk),
    folded: walk.folded,
    /** Words are in the field. */
    typed: words.trim() !== "",
    /** How many have an answer; a skipped one has none. */
    count: walk.given.filter((each) => each && (each.chosen.length > 0 || each.words)).length,
    /** Every other question is answered or skipped: answering this one sends them all. */
    last: isLast(card),
    /** Send with an empty field would show another open question, or unfold the card. */
    moves: open !== undefined && (open !== walk.at || walk.folded),
  };
}

export function useQuestions(
  asking: Asking | undefined,
  words: string,
  setWords: (text: string) => void,
) {
  const questions = asking?.questions;
  const [walk, setWalk] = useWalk(questions);
  const keepWords = useWordsBack(asking, words, setWords);
  const question = walk && !asking?.sent ? questions?.[walk.at] : undefined;
  if (!asking || !questions || !walk || !question) return undefined;

  const send = (all: QuestionAnswer[], said: string) => {
    keepWords(said);
    setWords("");
    asking.onAnswer(all);
  };
  const card: Card = { questions, question, walk, setWalk, words, setWords, send };
  return {
    ...shown(card),
    fold: (folded: boolean) => {
      setWalk({ ...walk, folded });
    },
    /** Look at the question `by` away. */
    look: (by: number) => {
      show(card, walk, walk.at + by);
    },
    /** Pick an option: the answer, or one more box of a question that takes several. */
    pick: (label: string) => {
      if (!question.several) answer(card, [label], words);
      else setWalk(toggled(walk, question, label));
    },
    /** Answer a question that takes several with its boxes and what is written. */
    next: () => {
      answer(card, chosenOf(walk), words);
    },
    skip: () => {
      answer(card, [], "");
    },
    submit: (filed: boolean) => {
      submit(card, filed);
    },
    takeAll: takeEvery(card),
  };
}

export type Questions = NonNullable<ReturnType<typeof useQuestions>>;
