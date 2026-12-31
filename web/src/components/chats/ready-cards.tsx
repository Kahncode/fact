import { useNavigate } from "@tanstack/react-router";
import { useEffect, useEffectEvent, useRef, useState, type PointerEvent } from "react";

import type { ReadyChat } from "@/api/device-queries";
import { CHAT_STATES } from "@/components/chats/model";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status-dot";
import { POPOVER_SURFACE } from "@/components/ui/surface";
import { useReadyCards } from "@/lib/ready-chats";
import { cn } from "@/lib/utils";

// The other chats that are ready while fact is in front (docs/design/components-product.md, ReadyCards): a card each,
// over the page under the header at the right, across the top on a narrow window. A press opens the chat; a swipe to
// either side, Close or 4 seconds take the card away, but never while it is touched, hovered or holds the focus.

export const CARD_MS = 4_000;
const SWIPE_PX = 80; // from here a swipe dismisses; a shorter one goes back
const PRESS_PX = 8; // a pointer that moved further did not press

/** Follow a pointer's sideways drag: how far the card is, and whether it was a drag, which presses nothing. */
function useSwipe(onSwiped: () => void) {
  const start = useRef<number | undefined>(undefined);
  const dragged = useRef(false);
  const [by, setBy] = useState(0);
  const release = () => {
    start.current = undefined;
    setBy(0);
  };
  return {
    by,
    dragged,
    on: {
      onPointerDown: (event: PointerEvent) => {
        start.current = event.clientX;
        dragged.current = false;
      },
      onPointerMove: (event: PointerEvent) => {
        if (start.current === undefined) return;
        const moved = event.clientX - start.current;
        if (Math.abs(moved) > PRESS_PX) dragged.current = true;
        setBy(moved);
      },
      onPointerUp: (event: PointerEvent) => {
        const swiped =
          start.current !== undefined && Math.abs(event.clientX - start.current) >= SWIPE_PX;
        release();
        if (swiped) onSwiped();
      },
      onPointerCancel: release,
    },
  };
}

/** Dismiss the card 4 seconds after its reply `message` came, or after it was last `held`. */
function useLeaving(message: number, held: boolean, onDismiss: () => void) {
  const leave = useEffectEvent(onDismiss);
  useEffect(() => {
    if (held) return undefined;
    const timer = setTimeout(() => {
      leave();
    }, CARD_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [held, message]);
}

/** What a card says: the chat's title and project, then its state. */
function CardFace({ chat }: { chat: ReadyChat }) {
  const { status, word } = CHAT_STATES[chat.state];
  return (
    <>
      <Icon name="ai" className="mt-0.5 shrink-0" />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="flex items-baseline gap-2">
          <span className="min-w-0 flex-1 truncate font-medium">{chat.title}</span>
          <span className="text-xs text-muted-foreground">{chat.project}</span>
        </span>
        <span className="flex items-center gap-1.5 text-ink-muted">
          <StatusDot status={status} size={8} />
          {word}
        </span>
      </span>
    </>
  );
}

function ReadyCard({
  chat,
  onOpen,
  onDismiss,
}: {
  chat: ReadyChat;
  onOpen: () => void;
  onDismiss: () => void;
}) {
  const [hovered, setHovered] = useState(false); // touched too: a finger enters as it lands and leaves as it lifts
  const [focused, setFocused] = useState(false);
  const swipe = useSwipe(onDismiss);
  useLeaving(chat.message_id, hovered || focused, onDismiss);
  return (
    <div
      {...swipe.on}
      onPointerEnter={() => {
        setHovered(true);
      }}
      onPointerLeave={() => {
        setHovered(false);
        swipe.on.onPointerCancel();
      }}
      onFocus={() => {
        setFocused(true);
      }}
      onBlur={() => {
        setFocused(false);
      }}
      style={swipe.by === 0 ? undefined : { transform: `translateX(${String(swipe.by)}px)` }}
      className={cn(
        POPOVER_SURFACE,
        "pointer-events-auto flex touch-pan-y items-start gap-2 p-3 text-sm select-none",
      )}
    >
      <button
        type="button"
        onClick={() => {
          if (!swipe.dragged.current) onOpen();
        }}
        className="flex min-w-0 flex-1 items-start gap-2 text-left"
      >
        <CardFace chat={chat} />
      </button>
      <Button
        variant="ghost"
        size="icon-xs"
        aria-label={`Dismiss ${chat.title}`}
        onClick={onDismiss}
      >
        <Icon name="close" />
      </Button>
    </div>
  );
}

export function ReadyCards({ chats }: { chats: readonly ReadyChat[] }) {
  const { cards, dismiss } = useReadyCards(chats);
  const navigate = useNavigate();
  return (
    // there before any card, so a screen reader says the first one; it takes no pointer from the page under it
    <div
      role="status"
      aria-label="Chats ready for you"
      className="pointer-events-none fixed top-26 right-5 z-60 flex w-90 flex-col gap-2 max-lg:top-[calc(0.5rem+env(safe-area-inset-top))] max-lg:right-2 max-lg:left-2 max-lg:w-auto"
    >
      {cards.map((chat) => (
        <ReadyCard
          key={chat.run_id}
          chat={chat}
          onDismiss={() => {
            dismiss(chat.run_id);
          }}
          onOpen={() => {
            dismiss(chat.run_id);
            const params = { project: chat.project, key: chat.key };
            void navigate({ to: "/projects/$project/chats/$key", params });
          }}
        />
      ))}
    </div>
  );
}
