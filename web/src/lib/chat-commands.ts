import type { Schemas } from "@/api/client";

// The commands a chat's message can start with (docs/spec/ui-chats.md, The composer: Commands): the repository's
// skills, then `/compact`, as the harness last reported them. The menu opens while the message is `/` and the name
// being typed, nothing after it, and lists the commands whose name holds what was typed.

export type ChatCommand = Schemas["AgentCommand"];

/** The name being typed after the leading `/` (possibly ""); undefined once the message is anything else. */
export function typedName(message: string): string | undefined {
  return /^\/(\S*)$/.exec(message)?.[1];
}

/** The commands whose name holds `typed`, skills first, each group in the order reported. */
export function matching(commands: readonly ChatCommand[], typed: string): ChatCommand[] {
  const wanted = typed.toLowerCase();
  const found = commands.filter((c) => c.name.toLowerCase().includes(wanted));
  return [
    ...found.filter((c) => c.origin === "skill"),
    ...found.filter((c) => c.origin !== "skill"),
  ];
}

/** What the field holds once `command` is picked: its name and a space, its arguments to follow. */
export function picked(command: ChatCommand): string {
  return `/${command.name} `;
}
