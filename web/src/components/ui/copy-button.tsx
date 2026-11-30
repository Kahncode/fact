import { useEffect, useState, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

// The copy-to-clipboard button: the icon alone, its tooltip saying what it copies, a check for a moment once copied.
// `text` is read at the click, so a block can pass a function reading what it shows now.

const COPIED_MS = 1500;

export function CopyButton({
  text,
  label = "Copy to clipboard",
  className,
}: {
  text: string | (() => string);
  label?: string | undefined;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return undefined;
    const timer = setTimeout(() => {
      setCopied(false);
    }, COPIED_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [copied]);
  const copy = () => {
    const value = typeof text === "function" ? text() : text;
    void navigator.clipboard.writeText(value).then(() => {
      setCopied(true);
    });
  };
  return (
    <Tooltip content={copied ? "Copied" : label}>
      <button
        type="button"
        onClick={copy}
        aria-label={label}
        className={cn(
          "rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground",
          className,
        )}
      >
        <Icon name={copied ? "copied" : "copy"} className="size-3.5" />
      </button>
    </Tooltip>
  );
}

/**
 * A block with its copy button on its top right, in a column of its own beside the content, so a scrollbar of the
 * content (`children`, which scrolls itself and has no background of its own) never runs under it.
 */
export function CopyBox({
  text,
  label,
  className,
  children,
}: {
  text: string | (() => string);
  label?: string | undefined;
  /** The box's background, border and rounding. */
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cn("flex min-w-0 items-start", className)}>
      <div className="min-w-0 flex-1 self-stretch">{children}</div>
      <CopyButton text={text} label={label} className="m-0.5 shrink-0" />
    </div>
  );
}
