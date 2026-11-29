import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useEffect, useRef } from "react";

import { notificationsQuery, projectsQuery } from "@/api/queries";

// Desktop notifications while the app is open (docs/spec/11-ui-and-notifications.md, Notifications): one for every
// new notification, through the browser's Notification API. Permission is asked once, at the first click or key
// press (browsers ignore a request no gesture made). Clicking one opens its item in its project's inbox.

const ASKED_KEY = "fact.desktop-notifications.asked";
const RECENT = 20; // the newest notifications, read again on each change hint

/** The browser's Notification API, when it has one. */
function desktop(): typeof Notification | undefined {
  return "Notification" in window ? window.Notification : undefined;
}

function useAskOnce() {
  useEffect(() => {
    const api = desktop();
    if (api?.permission !== "default" || localStorage.getItem(ASKED_KEY)) {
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
  }, []);
}

/** Show a desktop notification for each notification created while the app is open. */
export function useDesktopNotifications() {
  useAskOnce();
  const navigate = useNavigate();
  const recent = useQuery(notificationsQuery({ resolved: "all", limit: RECENT }));
  const projects = useQuery(projectsQuery);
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
    for (const item of recent.data.filter((each) => each.id > since).reverse()) {
      const shown = new api(item.title, { body: item.body, tag: `fact-${String(item.id)}` });
      const project = projects.data?.find((known) => known.id === item.project_id)?.name;
      shown.onclick = () => {
        window.focus();
        shown.close();
        void (project
          ? navigate({ to: "/$project/inbox", params: { project }, search: { item: item.id } })
          : navigate({ to: "/" }));
      };
    }
  }, [recent.data, projects.data, navigate]);
}
