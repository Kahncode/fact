import "fake-indexeddb/auto";

import { cleanup, screen, waitFor } from "@testing-library/react";
import { HttpResponse } from "msw";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { OpenChat } from "@/components/chats/open-chat";
import {
  claimSavedChats,
  forgetSavedChats,
  leaveSavedChats,
  loadChat,
  saveChat,
  SAVED_CHATS,
} from "@/lib/chat-store";
import { signedIn } from "@/lib/session";
import { ADA, KEY, RUN, serve, TASK } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The chats saved on the device (docs/spec/ui-chats.md, Opening a chat again), on a real IndexedDB in memory. Each
// `openChat` has a cache of its own, as a page just loaded has.

const ID = `acme:${KEY}`;

function message(id: number, body: string, minute: number): Schemas["MessageOut"] {
  return {
    id,
    run_id: RUN.id,
    key: `m${String(id)}`,
    stage_id: "plan",
    author_type: "agent",
    author: "Plan",
    source: "session",
    questions: [],
    answers: [],
    files: [],
    files_deleted: false,
    body,
    at: `2026-11-29T08:${String(minute).padStart(2, "0")}:00Z`,
  };
}
const FIRST = message(1, "The first reply", 1);
const SECOND = message(2, "The second reply", 5);

function openChat() {
  return renderWithRouter(<OpenChat project="acme" chatKey={KEY} showProject={false} />);
}

/** Open the chat with `messages`, wait until the device has them, and leave the page. */
async function openAndLeave(messages = [FIRST, SECOND]) {
  serve();
  server.use(
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json(messages)),
  );
  openChat();
  await screen.findByText(messages[0]?.body ?? "");
  await waitFor(async () => {
    const queryKey = JSON.stringify(["runs", "detail", RUN.id]);
    const saved = await loadChat(ID);
    expect(saved?.answers.map((each) => JSON.stringify(each.queryKey))).toContain(queryKey);
  });
  cleanup();
}

/** Hold every answer of the API back until the returned function is called; then `refusal` answers, else what is served. */
function holdAll(refusal?: number) {
  let release: () => void = () => undefined;
  const until = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.untyped.get("/api/v1/*", async () => {
      await until;
      return refusal === undefined
        ? undefined
        : HttpResponse.json({ detail: "Not here" }, { status: refusal });
    }),
  );
  return () => {
    release();
  };
}

/** The keys the database itself holds: `loadChat` also answers nothing for a chat that is there but someone else's. */
async function keysOnDisk() {
  const done = <T,>(request: IDBRequest<T>) =>
    new Promise<T>((resolve, reject) => {
      request.onsuccess = () => {
        resolve(request.result);
      };
      request.onerror = () => {
        reject(request.error ?? new Error("IndexedDB failed"));
      };
    });
  const database = await done(indexedDB.open("fact-chats"));
  const stores = database.transaction(["chats", "owner"]);
  const [chats, owner] = await Promise.all([
    done(stores.objectStore("chats").getAllKeys()),
    done(stores.objectStore("owner").getAllKeys()),
  ]);
  database.close();
  return { chats, owner };
}

const conversation = () => screen.getByRole("region", { name: "Conversation" }).textContent;

beforeEach(async () => {
  await forgetSavedChats();
  claimSavedChats("7");
});
afterEach(() => {
  vi.unstubAllGlobals();
});

test("a saved chat draws before any answer, then takes the new messages once, in order", async () => {
  await openAndLeave();
  const asked: string[] = [];
  serve();
  server.use(
    http.get("/api/v1/runs/{run_id}/conversation", ({ request, response }) => {
      asked.push(new URL(request.url).search);
      // one said between the two and recorded late, one after both, and the last held, answered again
      return response(200).json([
        message(3, "Said in between", 3),
        SECOND,
        message(4, "The newest reply", 9),
      ]);
    }),
  );
  const release = holdAll();

  const { client } = openChat();
  await screen.findByText("The first reply");
  expect(conversation()).toContain("The second reply");
  expect(asked).toEqual([]);

  release();
  await screen.findByText("The newest reply");
  const said = ["The first reply", "Said in between", "The second reply", "The newest reply"];
  expect(conversation().match(/The first reply|Said in between|The \w+ reply/g)).toEqual(said);

  await client.invalidateQueries({ queryKey: ["runs", "conversation"] }); // what a change hint does
  expect(asked).toEqual(["?after=2&held=2&held_deleted=0", "?after=4&held=4&held_deleted=0"]);
});

test("a chat whose task started another run since draws the last one's messages and asks for what is new", async () => {
  await openAndLeave();
  const next = { ...RUN, id: "r2", created_at: "2026-12-01T08:00:00Z" };
  const asked: string[] = [];
  serve(undefined, next);
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, runs: [next, RUN] }),
    ),
    http.get("/api/v1/runs/{run_id}/conversation", ({ request, params, response }) => {
      asked.push(`${params.run_id}${new URL(request.url).search}`);
      return response(200).json(
        params.run_id === "r2" ? [{ ...message(3, "The new run's reply", 9), run_id: "r2" }] : [],
      );
    }),
  );

  openChat();
  await screen.findByText("The new run's reply");
  expect(conversation()).toContain("The first reply");
  expect(asked).toContain("r2?after=2&held=2&held_deleted=0");
});

test("opening a 21st chat drops the one opened the longest ago", async () => {
  for (let at = 1; at <= SAVED_CHATS; at++)
    await saveChat({ id: `acme:${String(at)}`, openedAt: at, answers: [] });
  await saveChat({ id: "acme:1", openedAt: 50, answers: [] }); // opened again
  await openAndLeave();

  expect(await loadChat("acme:2")).toBeUndefined();
  expect((await loadChat("acme:1"))?.openedAt).toBe(50);
  expect(await loadChat("acme:3")).toBeDefined();
});

test("signing out leaves nothing saved, and a tab still open saves nothing after it", async () => {
  await openAndLeave();
  const assign = vi.fn();
  vi.stubGlobal("location", { origin: window.location.origin, href: window.location.href, assign });
  server.use(http.post("/api/v1/auth/logout", () => new HttpResponse(null, { status: 204 })));

  vi.resetModules();
  const otherTab = await import("@/lib/session"); // the browser's store is one, what each tab knows its own
  await otherTab.signOut();

  expect(assign).toHaveBeenCalled();
  expect(await keysOnDisk()).toEqual({ chats: [], owner: [] });
  await saveChat({ id: "acme:late", openedAt: 1, answers: [] });
  expect(await keysOnDisk()).toEqual({ chats: [], owner: [] });
});

test("another person signed in on the browser never sees a saved chat, nor does a visitor", async () => {
  await openAndLeave();
  leaveSavedChats();
  expect(await loadChat(ID)).toBeUndefined();

  server.use(
    http.get("/api/v1/auth/session", ({ response }) => response(200).json({ ...ADA, user_id: 8 })),
  );
  await signedIn();
  expect(await loadChat(ID)).toBeUndefined();
  claimSavedChats("7"); // back: they were deleted, not hidden
  expect(await loadChat(ID)).toBeUndefined();
});

test.each([403, 404])(
  "a saved chat the API answers %i for is deleted, and the page says so",
  async (status) => {
    await openAndLeave();
    const release = holdAll(status);
    openChat();
    await screen.findByText("The first reply");

    release();
    await screen.findByText(new RegExp(`Could not load ${KEY}`));
    expect(screen.queryByText("The first reply")).toBeNull();
    expect(await loadChat(ID)).toBeUndefined();
  },
);
