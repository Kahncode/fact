import { expect, test } from "vitest";

import { agentSecrets, agentsOf, agentsToInstall } from "@/lib/agents";

test("a picked agent adds its secret, and Pi none when the project already names a provider's", () => {
  expect(agentSecrets(["OTHER"], ["claude-code", "codex", "pi"], "GROQ_API_KEY")).toEqual([
    "OTHER",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "CODEX_API_KEY",
    "GROQ_API_KEY",
  ]);
  expect(agentsOf(["OPENAI_API_KEY"])).toEqual(["pi"]);
  expect(agentSecrets(["OPENAI_API_KEY"], ["pi"], "GROQ_API_KEY")).toEqual(["OPENAI_API_KEY"]);
});

test("a local pool installs every agent picked, a docker pool Claude Code alone", () => {
  const ids = (runType: "docker" | "local") =>
    agentsToInstall(["claude-code", "codex", "pi"], runType).map(({ id }) => id);

  expect(ids("local")).toEqual(["claude-code", "codex", "pi"]);
  expect(ids("docker")).toEqual(["claude-code"]);
});
