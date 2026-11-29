import {
  Activity,
  Bot,
  ChartLine,
  CircleCheck,
  CircleX,
  Coins,
  ExternalLink,
  GitMerge,
  GitPullRequest,
  GitPullRequestClosed,
  Hand,
  House,
  Inbox,
  Info,
  ListOrdered,
  Pause,
  Pencil,
  Search,
  Settings,
  Sparkles,
  ShieldCheck,
  SquareCheck,
  Terminal,
  Timer,
  Workflow,
  type LucideIcon,
} from "lucide-react";

// fact's icon vocabulary: one icon per concept, so a concept always looks the same wherever it appears. Icons come
// from lucide-react (Lucide has no brand icons: the GitHub mark is `GitHubMark` in `@/components/icons`). Draw them
// with `<Icon name=... />`, 16px beside a label.

export const Icons = {
  home: House,
  inbox: Inbox,
  tasks: SquareCheck,
  runs: Activity,
  insights: ChartLine,
  settings: Settings,
  workflow: Workflow,
  queue: ListOrdered,
  cost: Coins,
  time: Timer,
  gate: Hand,
  pr: GitPullRequest,
  merged: GitMerge,
  prClosed: GitPullRequestClosed,
  agent: Bot,
  script: Terminal,
  checks: ShieldCheck,
  held: Pause,
  failed: CircleX,
  passed: CircleCheck,
  external: ExternalLink,
  edit: Pencil,
  ai: Sparkles,
  info: Info,
  search: Search,
} as const satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof Icons;

/** The icon of a step kind (`agent`, `shell`, `gate`, `github`, ...). */
export function stepKindIcon(kind: string): IconName {
  if (kind === "agent") return "agent";
  if (kind === "gate") return "gate";
  if (kind === "github") return "pr";
  if (kind === "checks") return "checks";
  return "script";
}
