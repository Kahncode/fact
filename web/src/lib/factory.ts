// The factory project (docs/spec/06-workflow-authoring.md, The factory project): the project `_factory`, the work the
// factory does for itself. System names start with `_`, which no name a person chooses may (the API refuses one).
// Its `.fact/` ships with fact, so nothing of it is edited from the UI.

export const FACTORY_PROJECT = "_factory";

export function isFactory(project: string): boolean {
  return project === FACTORY_PROJECT;
}

/** Whether the registry holds no project but the factory's own: the user home then opens New project. */
export function noProjectYet(projects: readonly { name: string }[]): boolean {
  return projects.every((project) => isFactory(project.name));
}

/** The project name New project suggests for a repository: its name without the leading `_` system names keep. */
export function suggestedName(home: string): string {
  return (home.split("/")[1] ?? "").replace(/^_+/, "");
}
