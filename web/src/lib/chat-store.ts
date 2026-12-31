// The last chats opened, saved on the device (docs/spec/ui-chats.md, Opening a chat again): one IndexedDB database, a
// record per chat with the API's answers its page is drawn from. It belongs to one person: `claimSavedChats` empties it
// of anyone else's, and no chat is read or written unless the database's owner is who this tab knows is signed in, so a
// tab left open after a sign-out or a switch in another one saves nothing. Losing it changes nothing but speed: every
// failure (no IndexedDB, a full disk, a database that does not open) is a chat that is not saved.

const DATABASE = "fact-chats";
const CHATS = "chats";
const OWNER = "owner";
const BY_OPENED = "openedAt";
/** How many chats are kept, the last opened. */
export const SAVED_CHATS = 20;
/** How long opening a chat and signing out wait for the store: a database that hangs is one that is missing. */
const WAIT_MS = 500;

/** One answer of the API, as the app's cache holds it. */
export interface SavedAnswer {
  queryKey: readonly unknown[];
  data: unknown;
  updatedAt: number;
}

export interface SavedChat {
  /** The chat's project and key (`chatId`). */
  id: string;
  openedAt: number;
  answers: SavedAnswer[];
}

/** Who this tab knows is signed in, and the API's shapes this UI reads; undefined signed out, or not known yet. */
let owner: string | undefined;
let opening: Promise<IDBDatabase> | undefined;

function answer<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => {
      resolve(request.result);
    };
    request.onerror = () => {
      reject(request.error ?? new Error("IndexedDB failed"));
    };
  });
}

async function open(): Promise<IDBDatabase> {
  const request = indexedDB.open(DATABASE, 1);
  request.onupgradeneeded = () => {
    request.result.createObjectStore(CHATS, { keyPath: "id" }).createIndex(BY_OPENED, BY_OPENED);
    request.result.createObjectStore(OWNER);
  };
  const database = await answer(request);
  const reopen = () => {
    opening = undefined;
  };
  database.onclose = reopen; // the browser took it back: the next use opens it again
  database.onversionchange = () => {
    database.close();
    reopen();
  };
  return database;
}

/** Run `work` in one transaction of the whole store, and wait for it to be kept; undefined when anything fails. */
async function transact<T>(
  mode: IDBTransactionMode,
  work: (chats: IDBObjectStore, owners: IDBObjectStore) => Promise<T>,
): Promise<T | undefined> {
  try {
    opening ??= open();
    const transaction = (await opening).transaction([CHATS, OWNER], mode);
    const kept = new Promise<void>((resolve, reject) => {
      transaction.oncomplete = () => {
        resolve();
      };
      transaction.onabort = () => {
        reject(transaction.error ?? new Error("IndexedDB gave up"));
      };
    });
    const [done] = await Promise.all([
      work(transaction.objectStore(CHATS), transaction.objectStore(OWNER)),
      kept,
    ]);
    return done;
  } catch {
    opening = undefined;
    return undefined;
  }
}

/** Whether a chat may be saved here: someone is signed in, on a browser that has IndexedDB. */
export function canSaveChats(): boolean {
  return owner !== undefined && "indexedDB" in globalThis;
}

/** `person` is signed in: the chats saved for anyone else are deleted, and those an older API answered. */
export function claimSavedChats(person: string): void {
  const claimed = `${__FACT_API_SCHEMA__}:${person}`;
  if (owner === claimed) return;
  owner = claimed;
  void transact("readwrite", async (chats, owners) => {
    if ((await answer(owners.get(OWNER))) === claimed) return;
    chats.clear();
    owners.put(claimed, OWNER);
  });
}

/** Nobody is signed in: nothing is read or saved. The chats stay for who comes back. */
export function leaveSavedChats(): void {
  owner = undefined;
}

/** Signing out: delete every chat, and whose they were. */
export async function forgetSavedChats(): Promise<void> {
  owner = undefined;
  await inTime(
    transact("readwrite", async (chats, owners) => {
      chats.clear();
      await answer(owners.clear());
    }),
  );
}

/** `work`, or undefined once it took too long: the next use then opens the database again. */
function inTime<T>(work: Promise<T>): Promise<T | undefined> {
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      opening = undefined;
      resolve(undefined);
    }, WAIT_MS);
    void work.then((done) => {
      clearTimeout(timer);
      resolve(done);
    });
  });
}

/** The chat as it was saved, if it was, for who is signed in. */
export async function loadChat(id: string): Promise<SavedChat | undefined> {
  if (!canSaveChats()) return undefined;
  const reader = owner;
  const saved = await inTime(
    transact("readonly", async (chats, owners) =>
      (await answer(owners.get(OWNER))) === reader
        ? ((await answer(chats.get(id))) as SavedChat | undefined)
        : undefined,
    ),
  );
  return owner === reader ? saved : undefined;
}

/** Save the chat in place of what was saved of it; the least recently opened go past `SAVED_CHATS`. */
export async function saveChat(chat: SavedChat): Promise<void> {
  if (!canSaveChats()) return;
  const writer = owner;
  await transact("readwrite", async (chats, owners) => {
    if ((await answer(owners.get(OWNER))) !== writer) return;
    chats.put(chat);
    const oldestFirst = await answer(chats.index(BY_OPENED).getAllKeys());
    for (const each of oldestFirst.slice(0, -SAVED_CHATS)) chats.delete(each);
  });
}

/** Delete one chat: the API does not let the person read it any more. */
export async function dropChat(id: string): Promise<void> {
  if (canSaveChats()) await transact("readwrite", (chats) => answer(chats.delete(id)));
}
