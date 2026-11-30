import { useCallback, useEffect, useRef, useState } from "react";

import { useShortcuts } from "@/components/shell/use-shortcuts";
import { CloseButton } from "@/components/ui/close-button";
import { OPEN_HELP, SHORTCUTS } from "@/lib/shortcuts";

/** The shortcuts that work on every page, and the help `?` (or `openShortcutsHelp`) opens. */
export function Shortcuts({ project }: { project: string | undefined }) {
  const [help, setHelp] = useState(false);
  const close = useCallback(() => {
    setHelp(false);
  }, []);
  const open = useCallback(() => {
    setHelp(true);
  }, []);
  useShortcuts(project, open);
  useEffect(() => {
    window.addEventListener(OPEN_HELP, open);
    return () => {
      window.removeEventListener(OPEN_HELP, open);
    };
  }, [open]);
  return help ? <ShortcutsHelp onClose={close} /> : null;
}

/** The `?` help: every shortcut. Escape, the close button or a click beside it closes it. */
export function ShortcutsHelp({ onClose }: { onClose: () => void }) {
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeButton.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-ink/30 px-4 pt-[10vh]"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="shortcuts-title"
        className="max-h-[80vh] w-full max-w-md overflow-y-auto rounded-md border bg-popover p-5 shadow-lg"
      >
        <div className="mb-3 flex items-center justify-between">
          <h2 id="shortcuts-title" className="font-heading text-lg">
            Keyboard shortcuts
          </h2>
          <CloseButton ref={closeButton} label="Close" onClick={onClose} className="-mr-2" />
        </div>
        {SHORTCUTS.map((section) => (
          <section key={section.title} className="mb-4 last:mb-0">
            <h3 className="mb-1 text-sm font-medium text-ink-muted">{section.title}</h3>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              {section.shortcuts.map((shortcut) => (
                <div key={shortcut.does} className="contents">
                  <dt className="flex gap-1">
                    {shortcut.keys.map((key) => (
                      <kbd key={key} className="rounded-sm border bg-card px-1.5 font-mono text-xs">
                        {key}
                      </kbd>
                    ))}
                  </dt>
                  <dd>{shortcut.does}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </div>
  );
}
