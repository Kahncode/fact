import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

const LABEL = "Search the inbox";
/** The longest search the API takes. */
const LONGEST = 300;

/** The Inbox's search (docs/spec/ui-inbox.md, Search): words of a task's key or title, or of an item's title. */
export function InboxSearchField({
  value,
  onChange,
  focused = false,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  /** Takes the focus as it shows: its button was pressed. */
  focused?: boolean;
  className?: string;
}) {
  return (
    <Input
      type="search"
      size="sm"
      icon={<Icon name="search" />}
      className={className ?? "w-full"}
      aria-label={LABEL}
      placeholder="Key or title"
      maxLength={LONGEST}
      autoFocus={focused}
      value={value}
      onChange={(event) => {
        onChange(event.target.value);
      }}
    />
  );
}

/** The narrow window's search button, beside the views' button: it opens the field under both, and closes it. */
export function InboxSearchButton({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return (
    <Button
      variant="secondary"
      size="icon"
      aria-label={LABEL}
      aria-expanded={open}
      className={cn("size-11", open && "bg-sage-soft")}
      onClick={onToggle}
    >
      <Icon name="search" />
    </Button>
  );
}
