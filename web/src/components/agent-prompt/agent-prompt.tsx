import { useEffect, useState } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { CopyBox } from "@/components/ui/copy-button";

// A prompt for the person's own coding agent (docs/design/components-product.md, AgentPrompt): where to paste it, then
// the prompt in a sunken `CopyBox` of at most 12 lines that scrolls past them, and Copy prompt, which copies it whole.

const COPIED_MS = 1500;

export function AgentPrompt({ repository, prompt }: { repository: string; prompt: string }) {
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
    void navigator.clipboard.writeText(prompt).then(() => {
      setCopied(true);
    });
  };
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm">
          Paste this into your coding agent, in your checkout of{" "}
          <span className="font-mono">{repository}</span>.
        </p>
        <Button type="button" size="sm" onClick={copy}>
          <Icon name={copied ? "copied" : "copy"} />
          {copied ? "Copied" : "Copy prompt"}
        </Button>
      </div>
      <CopyBox
        text={prompt}
        label="Copy the prompt"
        scroll="max-h-60"
        className="rounded-md border bg-paper-sunken"
      >
        <pre
          aria-label="The prompt"
          className="p-3 font-mono text-xs leading-5 wrap-anywhere whitespace-pre-wrap"
        >
          {prompt}
        </pre>
      </CopyBox>
    </div>
  );
}
