import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectProblemsQuery, projectQuery } from "@/api/queries";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";
import { useAllowed } from "@/lib/access";

// Whether fact can run a project's chat now (docs/spec/ui-chats.md, In fact or with your agent): a runner of its pool is
// connected and, for AI edit, its `.fact/project.yaml` reads. They come from the project's problems and its
// `settings_error`, as the runners are an admin's. Until they are read, fact can. A reader, whose button is off anyway,
// may not read the problems: they are not asked for.

/** Why no chat of the project runs in fact, from its problems. */
export function noRunner(problems: Schemas["ProjectProblem"][] | undefined): string | undefined {
  return problems?.some((problem) => problem.case === "no_runner")
    ? "No runner of the project is connected."
    : undefined;
}

/** Why fact cannot run this chat now; undefined while it can. */
export function useChatOff(project: string, chat: ChatSubject["chat"]): string | undefined {
  const { write } = useAllowed();
  const problems = useQuery({ ...projectProblemsQuery(project), enabled: write }).data;
  const edits = chat === "edit";
  const detail = useQuery({ ...projectQuery(project), enabled: edits }).data;
  if (edits && detail?.settings_error) return "fact cannot read .fact/project.yaml.";
  return noRunner(problems);
}
