import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { BannerLine } from "@/components/ui/banner-line";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

// The one banner, note and error box (docs/design/components.md, Components): a tone's tint at 10–15% over its
// surface with its border at 40–50%, an icon, a line, optional actions at the right. `banner` is the page-level one
// (the paused project): full width, no radius, only a bottom border, and one line at every width (`BannerLine`).

export type CalloutTone = "neutral" | "attention" | "error" | "success";

const CALLOUT_TONES: Record<CalloutTone, string> = {
  neutral: "border-border bg-card",
  attention: "border-status-waiting/50 bg-status-waiting/15",
  error: "border-status-failed/40 bg-status-failed/10",
  success: "border-status-passed/40 bg-status-passed/10",
};

// eslint-disable-next-line react-refresh/only-export-components -- a banner's lines share the tones' icons
export const CALLOUT_ICONS: Record<CalloutTone, IconName> = {
  neutral: "info",
  attention: "error",
  error: "failed",
  success: "done",
};

// eslint-disable-next-line react-refresh/only-export-components -- as above
export const CALLOUT_ICON_TONES: Record<CalloutTone, string> = {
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
  second,
  end,
  under,
  role,
  className,
  children,
}: {
  tone?: CalloutTone;
  /** Its icon; the tone's own without, none with `null`. */
  icon?: IconName | null;
  /** Buttons or a link at its right. */
  actions?: ReactNode;
  /** The page-level banner: full width, square, a bottom border only, one line. */
  banner?: boolean;
  /** A banner's second action, its far right and the lines under its first (`BannerLine`). */
  second?: ReactNode;
  end?: ReactNode;
  under?: ReactNode;
  role?: "status" | "alert" | undefined;
  className?: string;
  children: ReactNode;
}) {
  const shown = icon === undefined ? CALLOUT_ICONS[tone] : icon;
  if (banner) {
    return (
      <div
        role={role}
        data-tone={tone}
        className={cn("min-w-0 shrink-0 border-b px-4 text-sm", CALLOUT_TONES[tone], className)}
      >
        <BannerLine
          icon={shown}
          iconClassName={CALLOUT_ICON_TONES[tone]}
          actions={actions}
          second={second}
          end={end}
        >
          {children}
        </BannerLine>
        {under}
      </div>
    );
  }
  return (
    <div
      role={role}
      data-tone={tone}
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border px-3 py-2 text-sm",
        CALLOUT_TONES[tone],
        className,
      )}
    >
      <div className="flex min-w-0 flex-[1_1_14rem] items-center gap-2">
        {shown !== null && (
          <Icon name={shown} className={cn("shrink-0", CALLOUT_ICON_TONES[tone])} />
        )}
        <div className="min-w-0 flex-1 wrap-anywhere">{children}</div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
