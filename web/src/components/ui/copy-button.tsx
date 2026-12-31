import { useEffect, useState, type ComponentProps, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

// The copy-to-clipboard button: the icon alone, its tooltip saying what it copies, a check for a moment once copied.
// `text` is read at the click, so a block can pass a function reading what it shows now, or fetching the whole of it.

const COPIED_MS = 1500;

export function CopyButton({
  text,
  label = "Copy to clipboard",
  size = "icon-xs",
  className,
}: {
  text: string | (() => string | Promise<string>);
  label?: string | undefined;
  size?: ComponentProps<typeof Button>["size"];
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
    const write = async (value: string) => {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    };
    // a string is written within the click, which Safari asks for
    void (typeof value === "string" ? write(value) : value.then(write));
  };
  return (
    <Tooltip content={copied ? "Copied" : label}>
      <Button
        variant="ghost"
        size={size}
        onClick={copy}
        aria-label={label}
        className={cn(size === "icon-xs" && "[&_svg]:size-3.5", className)}
      >
        <Icon name={copied ? "copied" : "copy"} />
      </Button>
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
  actions,
  children,
}: {
  text: string | (() => string);
  label?: string | undefined;
  /** The box's background, border and rounding. */
  className?: string;
  /** The box's maximum height, such as `max-h-[60vh]`; it scrolls past it. */
  scroll?: string | undefined;
  /** Buttons after Copy, in its style. */
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className={cn("min-w-0", scroll && ["overflow-y-auto", scroll], className)}>
      <span className="sticky top-0 z-10 float-right m-0.5 flex gap-0.5 bg-inherit">
        <CopyButton text={text} label={label} />
        {actions}
      </span>
      {children}
    </div>
  );
}
