import type { Schemas } from "@/api/client";
import type { ChoiceLabels } from "@/components/needs-you/gate-choice";
import { untrustedBlock } from "@/lib/untrusted";

// The gate's part of its chat's prompt (`chatPrompt`): the gate, its run, its question, and how the agent sends the
// answer through the API as the person, once the person has decided (docs/spec/ui-chats.md, In fact or with your agent).

interface Gate {
  runId: string;
  gateId: string;
  question: string;
  labels?: ChoiceLabels | undefined;
}

interface Around {
  factory: string;
  project: string;
  prs: Pick<Schemas["RunPR"], "url">[];
  /** How the API is called, and with which token. */
  calling: string;
  /** The run's task, written out. */
  task: string[];
}

/** What each decision means here: a choice's buttons, by the names its workflow gave them. */
function decisions(labels: Gate["labels"]): string {
  const yes = labels?.approve_label;
  const no = labels?.decline_label;
  return `\`approve\` ${yes ? `is **${yes}**` : "lets the run go on"}, \`reject\` ${no ? `is **${no}**` : "declines"}. The note is what the run's next agent reads: write in it what we decided, whole.`;
}

export function gateSection(gate: Gate, around: Around): string[] {
  const run = `${around.factory}/projects/${encodeURIComponent(around.project)}/runs/${gate.runId}`;
  const prs = around.prs.map((pr) => pr.url).join(", ");
  const api = `${around.factory}/api/v1/runs/${gate.runId}`;
  return [
    `The gate is \`${gate.gateId}\` of the run \`${gate.runId}\` (${run}).${prs ? ` The run's pull requests: ${prs}.` : ""} It asks:`,
    untrustedBlock(`gate ${gate.gateId}`, gate.question),
    ...around.task,
    "Read what the question is about, tell me what you recommend and why, and let me decide. Change no code.",
    `Once I have decided, and only then, send the answer. It is recorded as mine. ${around.calling}\n\n\`\`\`sh\ncurl --fail-with-body -X POST -H "Authorization: Bearer $FACT_API_TOKEN" -H "Content-Type: application/json" \\\n  -d '{"decision": "approve", "note": "<what we decided>"}' \\\n  "${api}/gates/${gate.gateId}"\n\`\`\`\n\n${decisions(gate.labels)} A 409 means the gate was answered meanwhile: tell me, and send nothing else.`,
  ];
}
