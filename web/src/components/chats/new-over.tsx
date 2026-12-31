import { useQuery } from "@tanstack/react-query";
import { useLocation, useParams } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import { projectsQuery } from "@/api/queries";
import { PickFirst } from "@/components/agent-prompt/pick-first";
import { allowed } from "@/lib/access";
import { NEW_CHAT } from "@/lib/chats";
import { useReadPageAbout } from "@/lib/page-about";
import { useShowChat } from "@/lib/show-chat";

/**
 * Starts a new chat over the page (docs/spec/ui-chats.md, A chat over any page): about what the page is about, or, from
 * a chat full screen over a page, what that page is. Outside a project it first asks which one, under the button that
 * `ask` wraps.
 */
export function useNewOver() {
  const show = useShowChat();
  const pageAbout = useReadPageAbout();
  const { project } = useParams({ strict: false });
  const over = useLocation({ select: ({ state }) => state.over });
  const [picking, setPicking] = useState(false);
  const projects = useQuery({ ...projectsQuery, enabled: picking });
  const start = () => {
    if (project === undefined) setPicking(true);
    else show({ project, key: NEW_CHAT, about: over ? over.about : pageAbout() });
  };
  const ask = (button: ReactNode) => (
    <PickFirst
      open={picking}
      onClose={() => {
        setPicking(false);
      }}
      menu="Which project?"
      choices={(projects.data ?? [])
        .filter(
          ({ status, access }) => status === "active" && allowed({ access, signedIn: true }).write,
        )
        .map(({ name }) => name)}
      empty={projects.isPending ? "Loading the projects…" : "No project you may write."}
      onPick={(picked) => {
        show({ project: picked, key: NEW_CHAT });
      }}
    >
      {button}
    </PickFirst>
  );
  return { start, ask };
}
