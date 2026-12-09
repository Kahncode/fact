import type { Schemas } from "@/api/client";

// Fix with AI's first message (docs/spec/11-ui-and-notifications.md, Refusals): what the agent of AI edit needs to fix a
// refused `.fact/`, prefilled in its composer and editable before Send. The error goes in whole, never cut.

/** The first message of the AI edit that fixes `refusal` of `home`, refused with `error`, on fact `factVersion`. */
export function fixMessage({
  refusal,
  error,
  home,
  factVersion,
}: {
  refusal: Schemas["Refusal"];
  error: string;
  home: string;
  factVersion: string | undefined;
}): string {
  const version = factVersion ?? "the factory's version";
  const sha = refusal.home_sha;
  const at = sha ? ` at ${sha} (https://github.com/${home}/commit/${sha})` : "";
  const where = refusal.file
    ? `${refusal.file}${refusal.line ? `, line ${String(refusal.line)}` : ""}`
    : "not known: the error names no file";
  const sandbox = refusal.sandbox ? `the sandbox \`${refusal.sandbox}\`` : "the sandbox";
  return [
    `fact refused \`.fact/\` of ${home}${at}. Fix it.`,
    "",
    "The error:",
    "",
    error,
    "",
    `File: ${where}.`,
    `The factory runs fact ${version}.`,
    "",
    "Fixed means:",
    "- `fact-check` (`python -m fact.sdk.check .fact`) passes;",
    `- ${sandbox} builds;`,
    `- the \`fact\` range in \`.fact/project.yaml\` includes ${version}, and the workflows pass the check at it.`,
  ].join("\n");
}
