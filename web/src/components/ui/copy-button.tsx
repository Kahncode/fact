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
 * A block with its copy button on its top right. The box scrolls itself (`scroll` caps its height) and the button sits
 * inside it, floated and sticky: the text wraps around it, it stays in view as the content scrolls, and it is always
 * left of the scrollbar. `children` must not scroll vertically themselves.
 */
export function CopyBox({
  text,
  label,
  className,
  scroll,
  children,
}: {
  text: string | (() => string);
  label?: string | undefined;
  /** The box's background, border and rounding. */
  className?: string;
  /** The box's maximum height, such as `max-h-[60vh]`; it scrolls past it. */
  scroll?: string | undefined;
  children: ReactNode;
}) {
  return (
    <div className={cn("min-w-0", scroll && ["overflow-y-auto", scroll], className)}>
      <CopyButton
        text={text}
        label={label}
        className="sticky top-0 z-10 float-right m-0.5 bg-inherit"
      />
      {children}
    </div>
  );
}
