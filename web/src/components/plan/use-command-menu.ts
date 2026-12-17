import { useId, useState, type KeyboardEvent } from "react";

import { matching, picked, typedName, type ChatCommand } from "@/lib/chat-commands";

// The composer's command menu, driven from its message field (docs/spec/ui-chats.md, The composer: Commands): open
// while the message is `/` and a name being typed, on the commands whose name holds it. The arrows move, Enter or Tab
// puts the active command in the field, Escape closes the menu until the message no longer starts with `/`. Enter
// sends only once it is closed: the field's own handler runs only for the keys this one leaves.

export interface CommandMenuState {
  id: string;
  open: boolean;
  options: ChatCommand[];
  active: number;
  setActive: (index: number) => void;
  choose: (command: ChatCommand) => void;
  /** The field's text changed: a message that no longer starts with `/` opens the menu again next time. */
  onChange: (text: string) => void;
  /** Handle a key while the menu is open; whether it took it (the field then ignores it). */
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => boolean;
}

export function useCommandMenu(
  commands: readonly ChatCommand[],
  value: string,
  setValue: (text: string) => void,
): CommandMenuState {
  const id = useId();
  const [dismissed, setDismissed] = useState(false);
  const [at, setAt] = useState({ typed: "", index: 0 });
  const typed = typedName(value);
  const options = typed === undefined || dismissed ? [] : matching(commands, typed);
  const open = options.length > 0;
  const active = at.typed === typed ? Math.min(at.index, options.length - 1) : 0;
  const setActive = (index: number) => {
    setAt({ typed: typed ?? "", index });
  };
  const choose = (command: ChatCommand) => {
    setValue(picked(command));
  };
  return {
    id,
    open,
    options,
    active,
    setActive,
    choose,
    onChange: (text) => {
      if (!text.startsWith("/")) setDismissed(false);
    },
    onKeyDown: (event) => {
      if (!open || event.nativeEvent.isComposing) return false;
      const move = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
      if (move !== 0) {
        setActive((active + move + options.length) % options.length);
      } else if ((event.key === "Enter" && !event.shiftKey) || event.key === "Tab") {
        const command = options[active];
        if (command) choose(command);
      } else if (event.key === "Escape") {
        setDismissed(true);
      } else {
        return false;
      }
      event.preventDefault();
      return true;
    },
  };
}
