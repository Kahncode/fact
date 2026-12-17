import { CLAUDE_TOKEN, type MachineOs, type RunType } from "@/lib/runners";

// The coding agents fact ships as harnesses (docs/spec/harnesses.md), as Connect a runner sets a machine up for
// them: each one's install, and the secret it signs in with (the SDK's `fact.sdk.harnesses` names them).

export type AgentId = "claude-code" | "codex" | "pi";

const CODEX_KEY = "CODEX_API_KEY";

/** The providers Pi signs in to with a key, and the secret of each (`PI_PROVIDER_KEYS`). */
export const PI_PROVIDERS = [
  { secret: "OPENROUTER_API_KEY", label: "OpenRouter" },
  { secret: "ANTHROPIC_API_KEY", label: "Anthropic" },
  { secret: "OPENAI_API_KEY", label: "OpenAI" },
  { secret: "GEMINI_API_KEY", label: "Google" },
  { secret: "DEEPSEEK_API_KEY", label: "DeepSeek" },
  { secret: "MISTRAL_API_KEY", label: "Mistral" },
  { secret: "GROQ_API_KEY", label: "Groq" },
  { secret: "XAI_API_KEY", label: "xAI" },
  { secret: "ZAI_API_KEY", label: "Z.ai" },
  { secret: "MOONSHOT_API_KEY", label: "Moonshot AI" },
] as const;

interface Agent {
  id: AgentId;
  label: string;
  /** Its command, which the harness looks for in the PATH. */
  command: string;
  /** Its official one-line install. */
  install: Record<MachineOs, string>;
}

const CLAUDE_UNIX = "curl -fsSL https://claude.ai/install.sh | bash";
const CODEX_UNIX = "curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh";
const PI_UNIX = "curl -fsSL https://pi.dev/install.sh | sh";

export const AGENTS: readonly Agent[] = [
  {
    id: "claude-code",
    label: "Claude Code",
    command: "claude",
    install: {
      windows: 'powershell -ExecutionPolicy ByPass -c "irm https://claude.ai/install.ps1 | iex"',
      macos: CLAUDE_UNIX,
      linux: CLAUDE_UNIX,
    },
  },
  {
    id: "codex",
    label: "Codex",
    command: "codex",
    install: {
      windows:
        'powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"',
      macos: CODEX_UNIX,
      linux: CODEX_UNIX,
    },
  },
  {
    id: "pi",
    label: "Pi",
    command: "pi",
    install: {
      windows: 'powershell -ExecutionPolicy ByPass -c "irm https://pi.dev/install.ps1 | iex"',
      macos: PI_UNIX,
      linux: PI_UNIX,
    },
  },
];

const isPiKey = (name: string) => PI_PROVIDERS.some((provider) => provider.secret === name);

/** The agents a project's harnesses use, as the secrets they reference tell. */
export function agentsOf(secrets: readonly string[]): AgentId[] {
  const used: AgentId[] = [];
  if (secrets.includes(CLAUDE_TOKEN)) used.push("claude-code");
  if (secrets.includes(CODEX_KEY)) used.push("codex");
  if (secrets.some(isPiKey)) used.push("pi");
  return used;
}

/** The project's secrets, and those the agents picked besides need: `piKey` for Pi, unless the project names one. */
export function agentSecrets(
  secrets: readonly string[],
  agents: readonly AgentId[],
  piKey: string,
): string[] {
  const all = new Set(secrets);
  if (agents.includes("claude-code")) all.add(CLAUDE_TOKEN);
  if (agents.includes("codex")) all.add(CODEX_KEY);
  if (agents.includes("pi") && !secrets.some(isPiKey)) all.add(piKey);
  return [...all];
}

/**
 * The agents to install on the machine: each one picked on a `local` pool, which runs them there. A `docker` pool's
 * are in the sandbox image, so only Claude Code is, to make its token.
 */
export function agentsToInstall(agents: readonly AgentId[], runType: RunType): Agent[] {
  return AGENTS.filter(
    ({ id }) => agents.includes(id) && (runType === "local" || id === "claude-code"),
  );
}
