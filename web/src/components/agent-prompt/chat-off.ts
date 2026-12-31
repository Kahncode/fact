import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectProblemsQuery } from "@/api/queries";
import { useAllowed } from "@/lib/access";

// Whether fact can run a project's chats now (docs/spec/ui-chats.md, In fact or with your agent): a version of the
// project runs, and a runner of its pool is connected. Both come from the project's problems. Until they are read, fact
// can. A reader, whose button is off anyway, may not read the problems: they are not asked for.

type Problem = Schemas["ProjectProblem"];

/** The problems of a project's version: an error while no version runs, else a warning, the previous one running. */
const OF_THE_VERSION = new Set<Problem["case"]>([
  "config_refused",
  "factory_held",
  "access_refused",
  "repository_to_confirm",
]);

/** Why no chat of the project runs in fact, from its problems; undefined while one can. */
export function chatOff(problems: Problem[] | undefined): string | undefined {
  if (problems?.some((each) => OF_THE_VERSION.has(each.case) && each.severity === "error"))
    return "fact can run no version of the project.";
  if (problems?.some((each) => each.case === "no_runner"))
    return "No runner of the project is connected.";
  return undefined;
}

/** Why fact cannot run the project's chats now; undefined while it can. */
export function useChatOff(project: string): string | undefined {
  const { write } = useAllowed();
  return chatOff(useQuery({ ...projectProblemsQuery(project), enabled: write }).data);
}
