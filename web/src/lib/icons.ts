import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  Ellipsis,
  Menu,
  Ban,
  CalendarClock,
  Bell,
  BotMessageSquare,
  ChartNoAxesCombined,
  CirclePlay,
  ClipboardCopy,
  CircleCheck,
  CircleX,
  Coins,
  Copy,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  DiagramFlowHorizontal,
  DoorOpen,
  ExternalLink,
  FlaskConical,
  Gauge,
  GitCompareArrows,
  GitPullRequestArrow,
  Hand,
  House,
  Info,
  Lightbulb,
  Keyboard,
  ListFilter,
  ListOrdered,
  ListChecks,
  LogOut,
  MessageSquareDot,
  MessageCircleQuestionMark,
  MessageSquareWarning,
  Mic,
  Paperclip,
  Pause,
  Pencil,
  PencilSparkles,
  Search,
  Settings,
  ShieldCheck,
  SquareCheck,
  Terminal,
  Timer,
  TriangleAlert,
  User,
  X,
  CircleStop,
  Download,
  File,
  MessageSquarePlus,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  SendHorizontal,
  ThumbsDown,
  ThumbsUp,
  Trash,
  Mail,
  ListPlus,
  Monitor,
  MonitorDown,
  Moon,
  Sun,
  Globe,
  Lock,
  Maximize,
  Key,
  KeyRound,
  UserCheck,
  OctagonAlert,
  ShieldUser,
  Star,
  type LucideIcon,
} from "lucide-react";

import type { Schemas } from "@/api/client";

// fact's icon vocabulary: one icon per concept, so a concept always looks the same wherever it appears. Icons come
// from lucide-react (Lucide has no brand icons: the GitHub mark and the harnesses' are in `@/components/icons`). Draw them
// with `<Icon name=... />`, 16px beside a label.

export const Icons = {
  home: House,
  inbox: MessageSquareDot,
  tasks: SquareCheck,
  planned: PencilSparkles, // a task planned, not yet marked ready
  idea: Lightbulb, // an idea (`fact:idea`): a task that still needs a planning session
  runs: CirclePlay,
  insights: ChartNoAxesCombined,
  improve: FlaskConical, // the Improve tab, and its Experiments view: a change tried on a share of live runs
  benchmark: Gauge, // Improve's Benchmarks: fixed tasks replayed dry over time
  scorer: Star, // Improve's Scorers: project code that scores finished runs
  settings: Settings,
  workflow: DiagramFlowHorizontal,
  queue: ListOrdered,
  scheduled: CalendarClock, // a scheduled task (a cron in `.fact/schedules/`): the Tasks tab's Scheduled view; Connect later
  finished: ListChecks, // the closed tasks, newest closed first: the Tasks tab's Finished view
  cost: Coins,
  time: Timer,
  gate: MessageSquareWarning, // needs you: a message asking for action; the inbox (and header) holds them
  pr: GitPullRequestArrow, // every PR, whatever its state: the state is its color
  agent: BotMessageSquare,
  script: Terminal,
  checks: ShieldCheck,
  held: Pause, // every pause: a paused project or pool, Pause on a planning session
  needsHuman: Hand, // Needs human action: a person does what is asked (a gate's steps, a held task), then Done
  question: MessageCircleQuestionMark, // Needs instruction: a person answers a question or says how to go on
  failed: CircleX,
  error: TriangleAlert, // something to fix in a project's setup (`error` notifications)
  secret: KeyRound, // a secret scrubbed from what fact posted to GitHub (`secret_scrubbed` notifications)
  done: CircleCheck, // finishes something (Done on a held task, Commit plan), and a finished run
  external: ExternalLink,
  more: ChevronRight, // a heading that opens the page listing all of it (Home's sections)
  enter: DoorOpen, // enters a project once its setup is over (onboarding's Open <project>)
  back: ArrowLeft, // a detail page's Back to its list, in the narrow layout's header; Back to chat, from a file full screen; the question before, in a chat
  forward: ArrowRight, // the question after
  fold: ChevronDown, // folds a chat's question card to one line
  unfold: ChevronUp, // and opens it again
  menu: Menu, // the narrow layout's More: the project's other tabs, in a sheet
  actions: Ellipsis, // `⋯`: a page's other actions, in a sheet (the narrow layout)
  navGroup: ChevronDown, // a side navigation group's title, its items listed below it (`SideNav`)
  filters: ListFilter, // opens a list's filters and order in a sheet, and its Show results
  picker: ChevronDown, // a button opening a list to pick from (the composer's model picker)
  edit: Pencil,
  ai: BotMessageSquare, // any action that hands work to an agent (AI edit; Plan, Chat, Open chat, Continue)
  yourAgent: ClipboardCopy, // With your agent: a chat's prompt, to copy into the person's own coding agent
  info: Info,
  search: Search,
  previous: ChevronUp, // moves to the one before in a list stepped through: an error, a search match
  next: ChevronDown, // and to the one after
  copy: Copy, // copies a value or a block to the clipboard (`CopyButton`)
  copied: Check,
  fullScreen: Maximize, // opens a file full screen, after `copy` on a text
  file: File, // a chat's file that is only downloaded
  passed: Check, // a step of an action that passed (Commit plan's and Open PR's rows in a chat)
  close: X, // closes a panel or a dialog: always the icon alone (`CloseButton`)
  shortcuts: Keyboard,
  signOut: LogOut,
  user: User, // a session without an account: local `fact dev`
  apiTokens: Key, // a person's API tokens (`/account/api-tokens`), the user menu's API tokens
  install: MonitorDown, // the user menu's Install fact
  notify: Bell, // the user menu's Notify this device
  admin: ShieldUser, // the factory's admin pages (`/admin`), the user menu's Admin
  dangerZone: OctagonAlert, // the factory's halt and Stop all: Admin's Danger zone
  // actions: a button that does something gets its verb's icon before its label (Cancel gets none)
  start: Play, // starts work now: Run now, Resume project
  ready: ListPlus, // Mark ready: the task joins the scheduler's queue
  stop: CircleStop,
  instruct: MessageSquarePlus, // Add instruction
  approve: ThumbsUp,
  decline: ThumbsDown, // the other button of a choice (a gate with no need), beside `approve`
  retry: RotateCcw, // do it again: Reschedule a held task, Try again
  sync: RefreshCw,
  add: Plus, // creates something: New task, Add task (a benchmark task)
  compare: GitCompareArrows, // a comparison of an experiment's variants
  delete: Trash, // every discard or delete (Discard a planning draft)
  drop: Ban, // Drop: a task closed as not planned, nothing deleted
  attach: Paperclip, // attaches files to a chat's message
  dictate: Mic, // turns speech into the message's text
  send: SendHorizontal, // sends a message (the planning composer's Send)
  confirm: UserCheck, // Confirm a repository a project names: an admin of it vouches for it
  makePublic: Globe, // Make public: anyone reads the project
  makePrivate: Lock, // Make private
  download: Download,
  mail: Mail, // email: Keep me posted, Invite beta-tester, Send invitation, a factory admin's sign-in link (`/admin/login`)
  latest: ArrowDown, // brings a log or a transcript back to its last row, and follows it again (`VirtualList`)
  // the user menu's theme choice
  themeLight: Sun,
  themeDark: Moon,
  themeSystem: Monitor,
} as const satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof Icons;

/** The icon of what runs a step. */
export const STEP_EXECUTOR_ICONS: Record<Schemas["StepExecutor"], IconName> = {
  agent: "agent",
  shell: "script",
  github: "pr",
  gate: "gate",
  notify: "script",
};
