import { useContext, useEffect, useRef, useState } from "react";

import type { AgentStart } from "@/components/agent-prompt/use-agent-start";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { Sheet } from "@/components/ui/sheet";
import { useChatPlace, type ChatPlace } from "@/lib/chat-place";
import type { IconName } from "@/lib/icons";
import { SheetRowsContext, useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// Every button that starts a chat (docs/spec/ui-chats.md, In fact or with your agent; docs/design/components-product.md,
// AgentPrompt): its main part does the remembered choice, its arrow opens the two choices, and picking one does it and
// remembers it for every chat. While fact cannot run the chat, the main part gives the prompt and In fact is off with
// its reason, the remembered choice kept. `useAgentStart` decides all that; this draws it.

const PLACES: { place: ChatPlace; label: string; icon: IconName; does: string }[] = [
  { place: "fact", label: "In fact", icon: "ai", does: "The project's runner runs it." },
  {
    place: "your_agent",
    label: "With your agent",
    icon: "yourAgent",
    does: "A prompt to paste into your own coding agent.",
  },
];

/** The arrow's name and its menu's; never the button's own label, which names the main part. */
const WHERE = "Where this chat runs";

const MENU_PX = 288; // `w-72`

interface SplitProps {
  label: string;
  start: AgentStart;
  variant?: "default" | "secondary" | "destructive";
  size?: "default" | "sm";
  /** The chat's start in flight. */
  pending?: boolean;
  /** The whole button is off: who sees it may not start this chat, or there is nothing to start. */
  disabled?: boolean;
}

/** The two choices, the remembered one ticked; In fact is off, with why, while fact cannot run the chat. */
function PlaceMenu({ start, onPick }: { start: AgentStart; onPick: (place: ChatPlace) => void }) {
  const remembered = useChatPlace();
  const rows = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // the arrow keys move from there
    rows.current?.querySelector<HTMLElement>("button:not(:disabled)")?.focus();
  }, []);
  return (
    <div ref={rows}>
      <Menu label={WHERE} className="p-0">
        {PLACES.map(({ place, label, icon, does }) => {
          const off = place === "fact" ? start.off : undefined;
          return (
            <MenuItem
              key={place}
              icon={icon}
              checked={place === remembered}
              disabled={off !== undefined}
              className={cn(off && "text-muted-foreground hover:bg-transparent")}
              onClick={() => {
                onPick(place);
              }}
            >
              <span className="flex min-w-0 flex-1 flex-col">
                {label}
                <span className="text-xs font-normal text-muted-foreground">{off ?? does}</span>
              </span>
            </MenuItem>
          );
        })}
      </Menu>
    </div>
  );
}

/** Which edge the menu lines up with: the left one, unless it would pass the window's edge or its scrolling pane's. */
function menuAlign(button: HTMLElement | null): "start" | "end" {
  if (!button) return "start";
  let pane = button.parentElement;
  while (pane && getComputedStyle(pane).overflowX === "visible") pane = pane.parentElement;
  const edge = Math.min(window.innerWidth, pane?.getBoundingClientRect().right ?? Infinity);
  return button.getBoundingClientRect().left + MENU_PX > edge ? "end" : "start";
}

const ARROW: Record<NonNullable<SplitProps["variant"]>, string> = {
  default: "border-l border-primary-foreground/25",
  secondary: "-ml-px",
  destructive: "border-l border-destructive-foreground/25",
};

const mainLabel = (label: string, place: ChatPlace) =>
  place === "fact" ? label : `${label} with your agent`;

/** In a sheet of actions, where a menu has no room to open: a row per choice. */
function SheetRows({ label, start, variant, pending = false, disabled = false }: SplitProps) {
  return PLACES.map(({ place, icon }) => {
    const off = place === "fact" ? start.off : undefined;
    return (
      <Button
        key={place}
        writes
        variant={variant}
        pending={place === "fact" && pending}
        disabled={disabled || off !== undefined}
        onClick={() => {
          start.start(place);
        }}
      >
        <Icon name={icon} />
        <span className="flex min-w-0 flex-col">
          {mainLabel(label, place)}
          {off && <span className="text-xs">{off}</span>}
        </span>
      </Button>
    );
  });
}

function Split({
  label,
  start,
  variant = "default",
  size = "default",
  pending = false,
  disabled = false,
}: SplitProps) {
  const [open, setOpen] = useState(false);
  const [align, setAlign] = useState<"start" | "end">("start");
  const root = useRef<HTMLSpanElement>(null);
  const narrow = useNarrow();
  const close = () => {
    setOpen(false);
  };
  const menu = (
    <PlaceMenu
      start={start}
      onPick={(place) => {
        close();
        start.start(place);
      }}
    />
  );
  const parts = (
    // a label too long for its place is cut, never the arrow beside it
    <span ref={root} className="inline-flex max-w-full">
      <Button
        writes
        type="button"
        variant={variant}
        size={size}
        pending={pending}
        disabled={disabled}
        className="min-w-0 shrink rounded-r-none focus-visible:z-10"
        onClick={() => {
          start.start();
        }}
      >
        <Icon name={start.place === "fact" ? "ai" : "yourAgent"} />
        <span className="truncate">{mainLabel(label, start.place)}</span>
      </Button>
      <Button
        writes
        type="button"
        variant={variant}
        size={size}
        disabled={disabled || pending}
        aria-label={WHERE}
        aria-haspopup="menu"
        aria-expanded={open}
        className={cn("rounded-l-none px-2 focus-visible:z-10", ARROW[variant])}
        onClick={() => {
          setAlign(menuAlign(root.current));
          setOpen(!open);
        }}
      >
        <Icon name="picker" />
      </Button>
    </span>
  );
  if (narrow) {
    return (
      <>
        {parts}
        <Sheet open={open} onClose={close} label={WHERE}>
          {menu}
        </Sheet>
      </>
    );
  }
  return (
    <Popover open={open} onClose={close} align={align} className="w-72 p-1" trigger={parts}>
      {menu}
    </Popover>
  );
}

export function AgentSplitButton(props: SplitProps) {
  const inSheet = useContext(SheetRowsContext);
  return (
    <>
      {inSheet ? <SheetRows {...props} /> : <Split {...props} />}
      {props.start.dialog}
    </>
  );
}
