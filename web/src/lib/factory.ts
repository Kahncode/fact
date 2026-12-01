// The factory project (docs/spec/06-workflow-authoring.md, The factory project): the reserved project `factory`, the
// work the factory does for itself. Its `.fact/` ships with fact, so nothing of it is edited from the UI.

export const FACTORY_PROJECT = "factory";

export function isFactory(project: string): boolean {
  return project === FACTORY_PROJECT;
}

/** Whether the registry holds no project but the factory's own: the user home is then its welcome. */
export function noProjectYet(projects: readonly { name: string }[]): boolean {
  return projects.every((project) => isFactory(project.name));
}
