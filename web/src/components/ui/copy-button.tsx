import { useEffect, useState } from "react";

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

/** A block's copy button, on its top right corner; the block's wrapper is `relative`. */
export function CornerCopy({
  text,
  label,
  className,
}: {
  text: string | (() => string);
  label?: string | undefined;
  /** Moves it, such as clear of a scrollbar. */
  className?: string;
}) {
  return (
    <CopyButton
      text={text}
      label={label}
      className={cn(
        "absolute top-1 right-1 bg-paper-raised/80 opacity-70 hover:opacity-100 focus-visible:opacity-100",
        className,
      )}
    />
  );
}
