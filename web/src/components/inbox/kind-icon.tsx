import { Icon } from "@/components/icons";
import { KIND_ICONS, KIND_LABELS, OTHER_KIND } from "@/components/inbox/model";
import { cn } from "@/lib/utils";

// What an inbox item is, at a glance: its kind's icon on a tinted square (`KIND_ICONS`), the same in the inbox, on
// Home and on the Needs you card. Its name is the label beside it, so the icon is decoration for a screen reader.

export function KindIcon({ kind, className }: { kind: string; className?: string }) {
  const { icon, tone } = KIND_ICONS[kind] ?? OTHER_KIND;
  return (
    <span
      aria-hidden="true"
      title={KIND_LABELS[kind] ?? kind}
      className={cn("grid size-6 shrink-0 place-items-center rounded-md", tone, className)}
    >
      <Icon name={icon} className="size-3.5" />
    </span>
  );
}

/** The kind's name in bold, then what the item needs: the muted line under a row's title. */
export function KindLine({ kind, ask }: { kind: string; ask: string }) {
  return (
    <span className="truncate text-xs text-muted-foreground">
      <span className="font-semibold">{KIND_LABELS[kind] ?? kind}</span> · {ask}
    </span>
  );
}
