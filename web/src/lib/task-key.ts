// Task keys as `fact.core.tasks.parse_key` reads them: `gh:owner/repo#12` (an issue) and `fact:<project>/<name>` (an
// internal task: a scheduled task, whose source is fact itself).

const GITHUB_KEY = /^gh:([A-Za-z0-9-]+\/(?!\.{1,2}#)[A-Za-z0-9._-]+)#([1-9]\d*)$/;

/** A task key's id alone: `gh:owner/repo#12` reads `#12`, `fact:app/nightly` reads `app/nightly`. */
export function shortKey(taskKey: string): string {
  const hash = taskKey.lastIndexOf("#");
  if (hash !== -1) return taskKey.slice(hash);
  return taskKey.slice(taskKey.indexOf(":") + 1);
}

/** An internal task (`fact:<project>/<name>`): fact is its source, with no task tracker and no relations. */
export function isInternalKey(taskKey: string): boolean {
  return taskKey.startsWith("fact:");
}

/** Whether `text` is a whole task key, an issue's or an internal task's. */
export function isTaskKey(text: string): boolean {
  return GITHUB_KEY.test(text) || /^fact:[^/]+\/.+$/.test(text);
}

/** The repository of an issue's key (`owner/repo`); none for an internal task. */
export function taskRepo(taskKey: string | null | undefined): string | undefined {
  return taskKey ? GITHUB_KEY.exec(taskKey)?.[1] : undefined;
}

/** The task's page in its tracker, from its key alone: an issue's GitHub page; an internal task has none. */
export function trackerUrl(taskKey: string): string | undefined {
  const [, repo, number] = GITHUB_KEY.exec(taskKey) ?? [];
  return repo && number ? `https://github.com/${repo}/issues/${number}` : undefined;
}

/** A piece of text: plain, or a task key as written (`text`) and the key it names. */
export type TextPart = string | { key: string; text: string };

// A key starts where no word, path or key character runs into it; an issue's number ends at a non-word character.
const BEFORE = String.raw`(?<![\w/.:#-])`;
const FULL_KEY = String.raw`gh:[A-Za-z0-9-]+/(?!\.{1,2}#)[A-Za-z0-9._-]+#[1-9]\d*(?!\w)`;

/** `repo` matching either case (GitHub names are case-insensitive), its other characters escaped. */
function anyCase(repo: string): string {
  return Array.from(repo) // a repository's name is ASCII
    .map((char) => {
      const lower = char.toLowerCase();
      const upper = char.toUpperCase();
      return lower === upper ? char.replace(/[.\-/]/g, "\\$&") : `[${lower}${upper}]`;
    })
    .join("");
}

function keyPattern(repo: string | undefined): RegExp {
  const short = repo && taskRepo(`gh:${repo}#1`) ? `|${anyCase(repo)}#[1-9]\\d*(?!\\w)` : "";
  return new RegExp(`${BEFORE}(?:${FULL_KEY}${short})`, "g");
}

/**
 * `text` split around the task keys it names: every full key (`gh:owner/repo#12`), and `owner/repo#12`
 * when `repo` (the project's task repository) is `owner/repo`. A bare `#12` is never one: it may be a PR.
 */
export function splitTaskKeys(text: string, repo?: string): TextPart[] {
  const parts: TextPart[] = [];
  let last = 0;
  for (const match of text.matchAll(keyPattern(repo))) {
    const found = match[0];
    const key = found.startsWith("gh:")
      ? found
      : `gh:${repo ?? ""}${found.slice(found.indexOf("#"))}`;
    if (match.index > last) parts.push(text.slice(last, match.index));
    parts.push({ key, text: found });
    last = match.index + found.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

/**
 * A session task, as `fact.core.tasks.is_session_task` reads it: the internal task New task creates
 * (`fact:<project>/plan-<n>`) or an old AI edit's (`fact:<project>/edit-<n>`), kept as history. Its page is its chat, and once
 * closed it stays as the record of its session.
 */
export function isSessionTaskKey(taskKey: string): boolean {
  return /^fact:[^/]+\/(?:plan|edit)-[1-9]\d*$/.test(taskKey);
}

/** A scorer's own task (`fact:<project>/scorer-<name>`), whose runs are its scoring runs: it is in no list. */
export function isScorerKey(taskKey: string): boolean {
  return /^fact:[^/]+\/scorer-/.test(taskKey);
}
