import { Link } from "@tanstack/react-router";
import type { MouseEvent, ReactNode } from "react";

import { useShowChat } from "@/lib/show-chat";

/**
 * A link to chat `chatKey` that a press opens over the page (`useShowChat`); a new tab or window opens its page. What a
 * button gives it (`asChild`) goes on the link.
 */
export function ChatLink({
  project,
  chatKey,
  onClick,
  ...props
}: {
  project: string;
  chatKey: string;
  className?: string;
  onClick?: (event: MouseEvent<HTMLAnchorElement>) => void;
  children: ReactNode;
}) {
  const show = useShowChat();
  return (
    <Link
      {...props}
      to="/projects/$project/chats/$key"
      params={{ project, key: chatKey }}
      onClick={(event) => {
        onClick?.(event);
        const elsewhere = event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
        if (event.defaultPrevented || elsewhere) return;
        event.preventDefault(); // the router's own navigation too
        show({ project, key: chatKey });
      }}
    />
  );
}
