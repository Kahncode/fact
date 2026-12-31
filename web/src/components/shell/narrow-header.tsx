import { Link, useLocation, useParams, useRouter } from "@tanstack/react-router";
import { useState } from "react";

import { useNewOver } from "@/components/chats/new-over";
import { Icon } from "@/components/icons";
import { PencilImage } from "@/components/pencil-image";
import { CommandBox } from "@/components/shell/command-box";
import { ChatsIcon } from "@/components/shell/notifications";
import { ProjectSwitcher } from "@/components/shell/project-switcher";
import { pageName } from "@/components/shell/tabs";
import { UserMenu } from "@/components/shell/user-menu";
import { Button } from "@/components/ui/button";
import { useAllowed } from "@/lib/access";
import { isChatsPath } from "@/lib/chat-popup";
import { backTarget, type BackTo, type NarrowFrame } from "@/lib/narrow";

// The narrow layout's header (docs/design/patterns.md, The narrow layout): one row of 56 px. The logo (Home), the
// project switcher with the page's name under it, the search, the chats icon (New chat in an open chat) and the avatar; on a detail page (`useNarrowFrame`'s
// `back`) Back takes the logo's place and the list it goes back to the switcher's, or the page's own title (an open step,
// an open chat, with its state and cost under it). The search icon opens the command box across the whole row.

const ICON_BUTTON = "size-11 text-ink";
const TITLE = "truncate font-heading text-lg leading-tight font-semibold";

/** Back to the list as it was: the history's entry when it is the one before, else the list with its last search. */
function BackButton({ back }: { back: BackTo }) {
  const router = useRouter();
  const goBack = () => {
    if (back.overPage) {
      router.history.back();
      return;
    }
    const { href, pathname } = router.buildLocation({
      to: back.to,
      params: back.params ?? {},
      search: back.search ?? {},
    });
    if (back.inPlace) {
      if (router.state.location.state.listBehind) router.history.back();
      else void router.navigate({ href, replace: true });
      return;
    }
    const target = backTarget(pathname);
    if ("historyBack" in target) router.history.back();
    else void router.navigate({ href: target.href });
  };
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={`Back to ${back.label}`}
      className={ICON_BUTTON}
      onClick={goBack}
    >
      <Icon name="back" className="size-5" />
    </Button>
  );
}

function Where({ frame }: { frame: NarrowFrame | null }) {
  const { project } = useParams({ strict: false });
  const { pathname } = useLocation();
  // an anonymous visitor has no project switcher: the project list is not public
  const { signedIn } = useAllowed();
  if (frame?.back)
    return (
      <span className="flex min-w-0 flex-1 flex-col px-1.5">
        {frame.title === undefined ? (
          <span className={TITLE}>{frame.back.label}</span>
        ) : (
          <h1 className={TITLE}>{frame.title}</h1>
        )}
        <span className="truncate text-xs text-ink-muted">
          {frame.line ?? project}
          {frame.state && (
            <>
              {" · "}
              <span role="status">{frame.state}</span>
            </>
          )}
          {frame.cost && <span className="font-mono"> · {frame.cost}</span>}
        </span>
      </span>
    );
  if (!signedIn)
    return (
      <span className="min-w-0 flex-1 truncate px-1.5 font-heading text-lg font-semibold">
        {project}
      </span>
    );
  return <ProjectSwitcher current={project} page={pageName(pathname)} />;
}

/** A chat about the page, with the chats' count; in an open chat, New chat. The Chats list has neither. */
function ChatAction({ frame }: { frame: NarrowFrame | null }) {
  const { pathname } = useLocation();
  const { signedIn } = useAllowed();
  const { start, ask } = useNewOver();
  if (!signedIn) return null;
  if (!isChatsPath(pathname)) return <ChatsIcon className={ICON_BUTTON} />;
  if (!frame?.newChat) return null;
  return ask(
    <Button
      writes
      variant="ghost"
      size="icon"
      aria-label="New chat"
      className={ICON_BUTTON}
      onClick={start}
    >
      <Icon name="add" className="size-5" />
    </Button>,
  );
}

export function NarrowHeader({ frame }: { frame: NarrowFrame | null }) {
  const [searching, setSearching] = useState(false);
  return (
    <header className="flex h-14 shrink-0 items-center gap-1 border-b bg-paper-raised px-1.5">
      {searching ? (
        <div className="flex min-w-0 flex-1 px-1.5">
          <CommandBox
            onLeave={() => {
              setSearching(false);
            }}
          />
        </div>
      ) : (
        <>
          {frame?.back ? (
            <BackButton back={frame.back} />
          ) : (
            <Link
              to="/"
              aria-label="fact home"
              className="grid size-11 shrink-0 place-items-center"
            >
              <PencilImage name="logomark" className="size-8" />
            </Link>
          )}
          <Where frame={frame} />
          <Button
            variant="ghost"
            size="icon"
            aria-label="Search"
            className={ICON_BUTTON}
            onClick={() => {
              setSearching(true);
            }}
          >
            <Icon name="search" className="size-5" />
          </Button>
          <ChatAction frame={frame} />
          <UserMenu />
        </>
      )}
    </header>
  );
}
