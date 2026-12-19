import type { Schemas } from "@/api/client";

const DEFAULT_BRANCH = "main"; // a repository's `default_branch` when `.fact/project.yaml` names none

/** The home repository's default branch, which holds the project's `.fact/` config. */
export function homeBranch(project: Pick<Schemas["ProjectOut"], "home_repo" | "repositories">) {
  const home = project.repositories.find(
    (repo) => repo.full_name.toLowerCase() === project.home_repo.toLowerCase(),
  );
  return home?.default_branch ?? DEFAULT_BRANCH;
}

/** GitHub's editor for a file of the project's home on its default branch ("Edit on GitHub"). */
export function editOnGitHubUrl(
  project: Pick<Schemas["ProjectOut"], "home_repo" | "repositories">,
  path: string,
) {
  return `https://github.com/${project.home_repo}/edit/${homeBranch(project)}/${path}`;
}

/**
 * A file of the project's home on GitHub, read-only, at `lines` (`#L3-L9`); without lines (a setting at its default,
 * not written in the file) GitHub's editor, where it can be added.
 */
export function viewOnGitHubUrl(
  project: Pick<Schemas["ProjectOut"], "home_repo" | "repositories">,
  path: string,
  lines: { start: number; end: number } | null | undefined,
) {
  if (!lines) return editOnGitHubUrl(project, path);
  const anchor = `#L${String(lines.start)}-L${String(lines.end)}`;
  return `https://github.com/${project.home_repo}/blob/${homeBranch(project)}/${path}${anchor}`;
}

/** A file of the base a project extends, on GitHub at the ref the project takes it at, at `lines` when known. */
export function baseFileUrl(
  base: Schemas["WorkflowBase"],
  path: string,
  lines: { start: number; end: number } | null | undefined,
) {
  const anchor = lines ? `#L${String(lines.start)}-L${String(lines.end)}` : "";
  return `https://github.com/${base.repo}/blob/${base.ref}/${path}${anchor}`;
}

/** The span covering every one of `lines` given; undefined when none is. */
export function spanOf(lines: readonly ({ start: number; end: number } | undefined)[]) {
  const known = lines.filter((range) => range !== undefined);
  if (known.length === 0) return undefined;
  return {
    start: Math.min(...known.map((range) => range.start)),
    end: Math.max(...known.map((range) => range.end)),
  };
}
