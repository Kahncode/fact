import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

// The one banner, note and error box (docs/web/design/DESIGN.md, Components): a tone's tint at 10–15% over its
// surface with its border at 40–50%, an icon, a line, optional actions at the right. `banner` is the page-level one
// (the paused project): full width, no radius, only a bottom border.

export type CalloutTone = "neutral" | "attention" | "error" | "success";

const CALLOUT_TONES: Record<CalloutTone, string> = {
  neutral: "border-border bg-card",
  attention: "border-status-waiting/50 bg-status-waiting/15",
  error: "border-status-failed/40 bg-status-failed/10",
  success: "border-status-passed/40 bg-status-passed/10",
};

const ICONS: Record<CalloutTone, IconName> = {
  neutral: "info",
  attention: "error",
  error: "failed",
  success: "passed",
};

const ICON_TONES: Record<CalloutTone, string> = {
  neutral: "text-ink-muted",
  attention: "text-ink",
  error: "text-status-failed",
  success: "text-status-passed",
};

export function Callout({
  tone = "neutral",
  icon,
  actions,
  banner = false,
  role,
  className,
  children,
}: {
  tone?: CalloutTone;
  /** Its icon; the tone's own without, none with `null`. */
  icon?: IconName | null;
  /** Buttons or a link at its right. */
  actions?: ReactNode;
  /** The page-level banner: full width, square, a bottom border only. */
  banner?: boolean;
  role?: "status" | "alert" | undefined;
  className?: string;
  children: ReactNode;
}) {
  const shown = icon === undefined ? ICONS[tone] : icon;
  return (
    <div
      role={role}
      data-tone={tone}
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm",
        banner ? "border-b px-4" : "rounded-md border",
        CALLOUT_TONES[tone],
        className,
      )}
    >
      <div className="flex min-w-0 flex-[1_1_14rem] items-center gap-2">
        {shown !== null && <Icon name={shown} className={cn("shrink-0", ICON_TONES[tone])} />}
        <div className="min-w-0 flex-1 wrap-anywhere">{children}</div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
