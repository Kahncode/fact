import type { ResultsAbout } from "@/api/results-chat-queries";
import {
  calling,
  docs,
  factoryUrl,
  opening,
  type PromptFacts,
} from "@/components/agent-prompt/prompt-parts";

// The prompt of a chat on results with the person's own agent (docs/spec/experiments.md, A chat on the results): where
// the results and the runs are, and that the person decides.

export interface ResultsSubject extends ResultsAbout {
  /** What a next step's button asks; none for Chat. */
  ask?: string;
}

const NAMED = { comparison: "comparison", experiment: "experiment", benchmark: "benchmark task" };

/** The subject's own reads. */
function reads(project: string, { subject, name }: ResultsAbout): string[] {
  const of = encodeURIComponent(name);
  if (subject === "comparison")
    return [
      `- The comparison, with its results per task and its report: \`GET ${project}/comparisons/${of}\``,
      `- Its runs: \`GET ${project}/comparisons/${of}/runs\``,
    ];
  if (subject === "experiment")
    return [
      `- The experiment, its arms with their measures and scores, its exposed runs and its reports: \`GET ${project}/experiments/${of}\``,
    ];
  return [
    `- The benchmark tasks, with where each stands: \`GET ${project}/benchmarks\``,
    `- The experiments it may be compared on: \`GET ${project}/experiments\``,
  ];
}

export function resultsPrompt(facts: PromptFacts, chat: ResultsSubject): string[] {
  const api = `${factoryUrl(facts)}/api/v1`;
  const project = `${api}/projects/${encodeURIComponent(facts.project.name)}`;
  const lines = [
    ...reads(project, chat),
    `- One run, with its steps, cost and errors: \`GET ${api}/runs/<run_id>\``,
  ];
  return [
    opening(
      facts,
      `Your job is to talk the results of its ${NAMED[chat.subject]} \`${chat.name}\` through with me, so I can decide what to do.`,
    ),
    docs(facts, [
      ["fact.md", "What fact is, and its terms"],
      ["config.md", "What an experiment is"],
      ["api.md", "The API and its tokens"],
    ]),
    `${calling(facts, "Read")}\n\n${lines.join("\n")}`,
    ...(chat.ask ? [chat.ask] : []),
    "Read the results and a few of the runs before you say anything. Tell me what they show, how sure you are, and what you would do next. Change nothing and start nothing: I decide, on the project's pages in fact.",
  ];
}
