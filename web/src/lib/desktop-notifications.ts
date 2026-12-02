import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useEffect, useRef } from "react";

import { notificationsQuery, projectsQuery } from "@/api/queries";
import type { Schemas } from "@/api/client";

// Desktop notifications while the app is open (docs/spec/11-ui-and-notifications.md, Notifications): one for every
// new notification, through the browser's Notification API. Permission is asked once, at the first click or key
// press (browsers ignore a request no gesture made). Clicking one opens its item in its project's inbox.

const ASKED_KEY = "fact.desktop-notifications.asked";
const RECENT = 20; // the newest notifications, read again on each change hint; older pages only when all are new
const MAX_PAGES = 50; // how far back to page for the new ones, at most

type Item = Schemas["NotificationOut"];

function listPage(client: QueryClient, offset: number) {
  return client.query(notificationsQuery({ resolved: "all", limit: RECENT, offset }));
}

/** The notifications newer than `since`, oldest first: the newest page, then older ones until one reaches `since`. */
async function newSince(
  client: QueryClient,
  newest: readonly Item[],
  since: number,
): Promise<Item[]> {
  const found = [...newest];
  let page: readonly Item[] = newest;
  for (let pages = 1; pages < MAX_PAGES; pages += 1) {
    if (page.length < RECENT || page.some((item) => item.id <= since)) {
      break;
    }
    page = await listPage(client, pages * RECENT);
    found.push(...page);
  }
  const unique = new Map(found.filter((item) => item.id > since).map((item) => [item.id, item]));
  return [...unique.values()].sort((a, b) => a.id - b.id);
}

/** The browser's Notification API, when it has one. */
function desktop(): typeof Notification | undefined {
  return "Notification" in window ? window.Notification : undefined;
}

function useAskOnce(enabled: boolean) {
  useEffect(() => {
    const api = desktop();
    if (!enabled || api?.permission !== "default" || localStorage.getItem(ASKED_KEY)) {
      return;
    }
    const ask = () => {
      localStorage.setItem(ASKED_KEY, "1");
      void api.requestPermission();
      remove();
    };
    const remove = () => {
      document.removeEventListener("pointerdown", ask);
      document.removeEventListener("keydown", ask);
    };
    document.addEventListener("pointerdown", ask);
    document.addEventListener("keydown", ask);
    return remove;
  }, [enabled]);
}

/**
 * Show a desktop notification for each notification created while the app is open; none for a public view
 * (`enabled` false), whose viewer has no notifications.
 */
export function useDesktopNotifications(enabled = true) {
  useAskOnce(enabled);
  const navigate = useNavigate();
  const client = useQueryClient();
  const recent = useQuery({ ...notificationsQuery({ resolved: "all", limit: RECENT }), enabled });
  const projects = useQuery({ ...projectsQuery, enabled });
  const seen = useRef<number | undefined>(undefined); // the newest id when the app opened, then the newest shown

  useEffect(() => {
    if (!recent.data) {
      return;
    }
    const newest = Math.max(0, ...recent.data.map((item) => item.id));
    const since = seen.current;
    seen.current = Math.max(since ?? 0, newest);
    const api = desktop();
    if (since === undefined || api?.permission !== "granted") {
      return; // what was there before the app opened is in the inbox, not news
    }
    const show = (items: readonly Item[]) => {
      for (const item of items) {
        const shown = new api(item.title, { body: item.body, tag: `fact-${String(item.id)}` });
        const project = projects.data?.find((known) => known.id === item.project_id)?.name;
        shown.onclick = () => {
          window.focus();
          shown.close();
          // One without a project opens in the inbox of every project, on Home.
          void (project
            ? navigate({
                to: "/projects/$project/inbox",
                params: { project },
                search: { item: item.id },
              })
            : navigate({ to: "/", search: { item: item.id } }));
        };
      }
    };
    void newSince(client, recent.data, since).then(show, () => {
      show(recent.data.filter((each) => each.id > since).reverse()); // an older page failed: the newest at least
    });
  }, [recent.data, projects.data, navigate, client]);
}
