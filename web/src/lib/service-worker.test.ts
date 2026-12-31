import { beforeEach, expect, test } from "vitest";

// `public/sw.js`, run as the browser does, against a registration that holds notifications by tag.

const source = Object.values(
  import.meta.glob<string>("../../public/sw.js", { query: "?raw", import: "default", eager: true }),
)[0];

interface Shown {
  title: string;
  options: { tag: string; silent: boolean; renotify: boolean; data: { url: string } };
  close: () => void;
}
interface Work {
  waitUntil: (work: Promise<unknown>) => void;
  data?: { json: () => unknown };
  notification?: { data: { url: string }; close: () => void };
}

let held: Shown[];
let windows: {
  visibilityState: string;
  focus: () => Promise<void>;
  postMessage: (m: unknown) => void;
}[];
let opened: string[];
let listeners: Map<string, (event: Work) => void>;

beforeEach(() => {
  held = [];
  windows = [];
  opened = [];
  listeners = new Map();
  const self = {
    addEventListener: (name: string, listener: (event: Work) => void) => {
      listeners.set(name, listener);
    },
    registration: {
      getNotifications: ({ tag }: { tag: string }) =>
        Promise.resolve(held.filter((each) => each.options.tag === tag)),
      showNotification: (title: string, options: Shown["options"]) => {
        const shown: Shown = {
          title,
          options,
          close: () => {
            held = held.filter((each) => each !== shown);
          },
        };
        held = [...held.filter((each) => each.options.tag !== options.tag), shown];
        return Promise.resolve();
      },
    },
    clients: {
      matchAll: () => Promise.resolve(windows),
      openWindow: (url: string) => {
        opened.push(url);
        return Promise.resolve();
      },
    },
  };
  // eslint-disable-next-line @typescript-eslint/no-implied-eval, @typescript-eslint/no-unsafe-call -- the file as served
  new Function("self", source ?? "")(self);
});

async function dispatch(name: string, event: Omit<Work, "waitUntil">) {
  let work: Promise<unknown> = Promise.resolve();
  listeners.get(name)?.({
    ...event,
    waitUntil: (each) => {
      work = each;
    },
  });
  await work;
}

const push = (sent: object) =>
  dispatch("push", { data: { json: () => ({ group: "tasks", body: "", url: "/", ...sent }) } });

const tasks = () => held.filter((each) => each.options.tag === "fact-tasks");

test("a group's notification is replaced, updated without an alert, then closed at zero, the other's kept", async () => {
  await push({ group: "chats", count: 1, title: "Export runs: your turn", alert: true });
  const chats = held[0];
  await push({ count: 1, title: "Pick a name", alert: true });
  await push({ count: 2, title: "2 tasks need you", alert: true });
  expect(tasks().map((each) => [each.title, each.options.silent, each.options.renotify])).toEqual([
    ["2 tasks need you", false, true],
  ]);
  await push({ count: 1, title: "Pick a name", alert: false });
  expect(tasks().map((each) => [each.title, each.options.silent, each.options.renotify])).toEqual([
    ["Pick a name", true, false],
  ]);
  await push({ count: 0, title: "", alert: false });
  expect(held).toEqual([chats]);
});

test("opening it goes to its page in the open window, else in a new one", async () => {
  await push({ count: 1, title: "Pick a name", url: "/projects/demo/inbox?item=2", alert: true });
  const click = () => {
    const notification = { data: { url: held[0]?.options.data.url ?? "" }, close: () => undefined };
    return dispatch("notificationclick", { notification });
  };
  await click();
  expect(opened).toEqual(["/projects/demo/inbox?item=2"]);

  const told: unknown[] = [];
  windows = [
    {
      visibilityState: "visible",
      focus: () => Promise.resolve(),
      postMessage: (message) => told.push(message),
    },
  ];
  await click();
  expect(opened).toHaveLength(1);
  expect(told).toEqual([{ open: "/projects/demo/inbox?item=2" }]);
});
