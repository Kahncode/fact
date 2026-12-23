import type { Schemas } from "@/api/client";

// Fix with AI's first message (docs/spec/project-problems.md, Refusals): what an agent needs to fix a refused `.fact/`.
// In fact it is prefilled in AI edit's composer and editable before Send; with the person's agent it is the heart of the
// prompt (`editPrompt`). The error goes in whole, never cut.

/** What Fix with AI knows of the problem; the project and the factory's version come with it (`fixMessage`). */
export interface Fix {
  /** The refusal; none for uses the check warns of, which refuse nothing. */
  refusal: Schemas["Refusal"] | undefined;
  error: string;
  /** An error a workflow's code raised in a run, at the refusal's file and line: nothing refused `.fact/`. */
  raised?: boolean;
}

const CHECK = "python -m fact.sdk.check .fact";

/** The first message of the AI edit that fixes `error` in the `.fact/` of `home`, on fact `factVersion`. */
export function fixMessage({
  refusal,
  error,
  raised,
  home,
  factVersion,
  check = CHECK,
}: Fix & {
  home: string;
  factVersion: string;
  /** The command that checks `.fact/` where the agent runs. */
  check?: string;
}): string {
  const sha = refusal?.home_sha;
  const at = sha ? ` at ${sha} (https://github.com/${home}/commit/${sha})` : "";
  const where = refusal?.file
    ? `${refusal.file}${refusal.line ? `, line ${String(refusal.line)}` : ""}`
    : "not known: the error names no file";
  const sandbox = refusal?.sandbox ? `the sandbox \`${refusal.sandbox}\`` : "the sandbox";
  const refused = raised
    ? `A workflow of ${home} raised an error in its code, which ended its run and paused the runner pool. Fix it.`
    : `fact refused \`.fact/\` of ${home}${at}. Fix it.`;
  return [
    refusal
      ? refused
      : `\`.fact/\` of ${home} uses what fact deprecated. Move it to the replacements.`,
    "",
    refusal ? "The error:" : "What is deprecated:",
    "",
    error,
    "",
    `File: ${where}.`,
    `The factory runs fact ${factVersion}.`,
    "",
    "Fixed means:",
    `- \`${check}\` passes${refusal ? "" : " with no deprecation warning"};`,
    `- ${sandbox} builds;`,
    `- the \`fact\` range in \`.fact/project.yaml\` includes ${factVersion}, and the workflows pass the check at it.`,
  ].join("\n");
}
