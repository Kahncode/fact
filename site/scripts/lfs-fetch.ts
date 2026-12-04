// `pnpm build`'s prebuild: replace the git LFS pointers under a folder with their objects, from GitHub's LFS batch API,
// as deploy/api/lfs_fetch.py does for the api image. The pencil masks (src/assets/pencil/) are in LFS, and a Cloudflare
// Pages build checks out without it, so they arrive as pointer files. Each pointer is swapped for its object, checked
// against the pointer's size and SHA-256; a file that is not a pointer is left alone, so a checkout with LFS (CI, a
// local clone) downloads nothing. Any failure fails the build. No Python, no packages: Node alone (its type stripping).
//
// Usage: node scripts/lfs-fetch.ts <folder> [--repository owner/name]
import { createHash } from "node:crypto";
import { readdir, readFile, stat, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const POINTER_HEADER = "version https://git-lfs.github.com/spec/v1\n";
const MAX_POINTER_BYTES = 1024; // git-lfs writes pointers well under this
const LFS_MEDIA_TYPE = "application/vnd.git-lfs+json";
const TIMEOUT_MS = 60_000;
export const DEFAULT_REPOSITORY = "Kahncode/fact";

export interface Pointer {
  oid: string;
  size: number;
}

/** The object an LFS pointer file names, or undefined when `path` is not one. */
export async function readPointer(path: string): Promise<Pointer | undefined> {
  if ((await stat(path)).size > MAX_POINTER_BYTES) return undefined;
  const text = (await readFile(path)).toString("utf8");
  if (!text.startsWith(POINTER_HEADER)) return undefined;
  const fields = new Map(
    text
      .split("\n")
      .filter((line) => line.includes(" "))
      .map((line) => [line.slice(0, line.indexOf(" ")), line.slice(line.indexOf(" ") + 1)]),
  );
  const oid = fields.get("oid")?.replace(/^sha256:/, "");
  const size = Number(fields.get("size"));
  if (!oid || !/^[0-9a-f]{64}$/.test(oid) || !Number.isSafeInteger(size) || size < 0) {
    throw new Error(`${path}: an LFS pointer without a valid oid and size`);
  }
  return { oid, size };
}

/** Every file under `folder`, sorted. */
async function files(folder: string): Promise<string[]> {
  const entries = await readdir(folder, { recursive: true, withFileTypes: true });
  return entries
    .filter((entry) => entry.isFile())
    .map((entry) => join(entry.parentPath, entry.name))
    .sort();
}

interface BatchAnswer {
  objects: {
    oid: string;
    error?: { message?: string };
    actions?: { download?: { href: string; header?: Record<string, string> } };
  }[];
}

/** Ask the repository's LFS batch API where to download each object (a public repository: no credentials). */
async function downloadActions(
  repository: string,
  objects: Pointer[],
  fetcher: typeof fetch,
): Promise<Map<string, { href: string; header?: Record<string, string> }>> {
  const response = await fetcher(`https://github.com/${repository}.git/info/lfs/objects/batch`, {
    method: "POST",
    headers: { Accept: LFS_MEDIA_TYPE, "Content-Type": LFS_MEDIA_TYPE },
    body: JSON.stringify({ operation: "download", transfers: ["basic"], objects }),
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  if (!response.ok)
    throw new Error(`the LFS batch API of ${repository} answered ${String(response.status)}`);
  const answer = (await response.json()) as BatchAnswer;
  const actions = new Map<string, { href: string; header?: Record<string, string> }>();
  for (const item of answer.objects) {
    if (item.error)
      throw new Error(
        `LFS object ${item.oid}: ${item.error.message ?? JSON.stringify(item.error)}`,
      );
    if (item.actions?.download) actions.set(item.oid, item.actions.download);
  }
  return actions;
}

/** Download one object and check it is the one the pointer names. */
async function download(
  action: { href: string; header?: Record<string, string> },
  pointer: Pointer,
  fetcher: typeof fetch,
): Promise<Buffer> {
  const response = await fetcher(action.href, {
    ...(action.header ? { headers: action.header } : {}),
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  if (!response.ok)
    throw new Error(`LFS object ${pointer.oid}: the download answered ${String(response.status)}`);
  const data = Buffer.from(await response.arrayBuffer());
  if (
    data.length !== pointer.size ||
    createHash("sha256").update(data).digest("hex") !== pointer.oid
  ) {
    throw new Error(
      `LFS object ${pointer.oid}: the download does not match the pointer's size and SHA-256`,
    );
  }
  return data;
}

/** Replace each LFS pointer under `folder` with its object; return the paths replaced. Throws on any failure. */
export async function fillPointers(
  folder: string,
  repository = DEFAULT_REPOSITORY,
  fetcher: typeof fetch = fetch,
): Promise<string[]> {
  const pointers = new Map<string, Pointer>();
  for (const path of await files(folder)) {
    const pointer = await readPointer(path);
    if (pointer) pointers.set(path, pointer);
  }
  if (pointers.size === 0) return [];
  const unique = [...new Map([...pointers.values()].map((p) => [p.oid, p])).values()];
  const actions = await downloadActions(repository, unique, fetcher);
  // Every object is downloaded and checked before any file is written, so a failure leaves the pointers as they were.
  const objects = new Map<string, Buffer>();
  for (const pointer of unique) {
    const action = actions.get(pointer.oid);
    if (!action)
      throw new Error(`LFS object ${pointer.oid}: the batch API gave no download for it`);
    objects.set(pointer.oid, await download(action, pointer, fetcher));
  }
  for (const [path, pointer] of pointers) {
    const data = objects.get(pointer.oid);
    if (data) await writeFile(path, data);
  }
  return [...pointers.keys()];
}

async function main(args: string[]): Promise<void> {
  const at = args.indexOf("--repository");
  const repository = at === -1 ? DEFAULT_REPOSITORY : args[at + 1];
  const folder = args.find((arg, i) => !arg.startsWith("--") && (at === -1 || i !== at + 1));
  if (!folder || !repository) {
    throw new Error("usage: node scripts/lfs-fetch.ts <folder> [--repository owner/name]");
  }
  const filled = await fillPointers(folder, repository);
  if (filled.length === 0) console.log(`lfs-fetch: no LFS pointer under ${folder}`);
  for (const path of filled) console.log(`lfs-fetch: ${path}`);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch((error: unknown) => {
    console.error(`lfs-fetch: ${error instanceof Error ? error.message : String(error)}`);
    process.exit(1);
  });
}
