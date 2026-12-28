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

/** A file of the project's home on GitHub, read-only. */
export function viewOnGitHubUrl(
  project: Pick<Schemas["ProjectOut"], "home_repo" | "repositories">,
  path: string,
) {
  return `https://github.com/${project.home_repo}/blob/${homeBranch(project)}/${path}`;
}

/** A file of the base a project extends, on GitHub at the ref the project takes it at. */
export function baseFileUrl(base: Schemas["WorkflowBase"], path: string) {
  return `https://github.com/${base.repo}/blob/${base.ref}/${path}`;
}
