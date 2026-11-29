import {
  BotMessageSquare,
  ChartNoAxesCombined,
  CirclePlay,
  CircleCheck,
  CircleX,
  Coins,
  DiagramFlowHorizontal,
  ExternalLink,
  GitMerge,
  GitPullRequestArrow,
  GitPullRequestClosed,
  House,
  Info,
  ListOrdered,
  MessageSquareDot,
  MessageSquareMore,
  Pause,
  Pencil,
  Search,
  Settings,
  Sparkles,
  ShieldCheck,
  SquareCheck,
  Terminal,
  Timer,
  type LucideIcon,
} from "lucide-react";

// fact's icon vocabulary: one icon per concept, so a concept always looks the same wherever it appears. Icons come
// from lucide-react (Lucide has no brand icons: the GitHub mark is `GitHubMark` in `@/components/icons`). Draw them
// with `<Icon name=... />`, 16px beside a label.

export const Icons = {
  home: House,
  inbox: MessageSquareDot,
  tasks: SquareCheck,
  runs: CirclePlay,
  insights: ChartNoAxesCombined,
  settings: Settings,
  workflow: DiagramFlowHorizontal,
  queue: ListOrdered,
  cost: Coins,
  time: Timer,
  gate: MessageSquareMore, // needs you: a message, like the inbox
  pr: GitPullRequestArrow,
  merged: GitMerge,
  prClosed: GitPullRequestClosed,
  agent: BotMessageSquare,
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
