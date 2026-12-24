import type { Schemas } from "@/api/client";

// The model a chat's next message goes with (docs/spec/ui-chats.md, The model picker).

type ChatChoices = Schemas["ChatChoices"];
type Choice = Schemas["ChoiceOut"];

export interface ModelPick {
  choices: ChatChoices | undefined;
  /** The person's pick, not sent yet; undefined: the chat's own (`choices.pick`). */
  picked: string | undefined;
  onPick: (name: string) => void;
}

/** The choice the next message goes with; none when the chat's step offers none. */
export function currentChoice({ choices, picked }: ModelPick): Choice | undefined {
  if (!choices?.step) return undefined;
  const all = choices.choices ?? [];
  return all.find((c) => c.name === (picked ?? choices.pick)) ?? all[0];
}
