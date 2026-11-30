import { useNavigate } from "@tanstack/react-router";
import { useEffect, useRef } from "react";

import { CloseButton } from "@/components/ui/close-button";
import {
  EVERYWHERE,
  goTarget,
  keyCaps,
  OPEN_HELP,
  openProjectSwitcher,
  sheetSections,
  useRegisteredShortcuts,
  useShortcuts,
  type GoKey,
  type Registered,
  type Shortcut,
} from "@/lib/shortcuts";

const GO: readonly { key: GoKey; page: string; across?: string }[] = [
  { key: "h", page: "Home" },
  { key: "i", page: "Inbox", across: "Home's inbox" },
  { key: "t", page: "Tasks", across: "Projects" },
  { key: "r", page: "Runs" },
  { key: "n", page: "Insights" },
  { key: "s", page: "Settings" },
];

/**
 * The shortcuts of every page: `g` then a key goes to a page of the current project (across projects outside one), `?`
 * opens the sheet. The sheet itself is shown while `open`.
 */
export function Shortcuts({
  project,
  open,
  onOpenChange,
}: {
  project: string | undefined;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const navigate = useNavigate();
  const shortcuts: Shortcut[] = [
    // `g s` and `g n` only in a project: there is no factory Settings page nor numbers across projects
    ...GO.filter(({ key }) => project !== undefined || (key !== "s" && key !== "n")).map(
      ({ key, page, across }) => ({
        keys: ["g", key],
        label: `Go to ${project ? page : (across ?? page)}`,
        run: () => {
          void navigate(goTarget(key, project));
        },
      }),
    ),
    { keys: ["g", "p"], label: "Open the project switcher", run: openProjectSwitcher },
    {
      keys: ["?"],
      label: "Show the keyboard shortcuts",
      run: () => {
        onOpenChange(true);
      },
    },
  ];
  useShortcuts(EVERYWHERE, shortcuts);
  // the user menu's Keyboard shortcuts opens the sheet too (`openShortcutsHelp`)
  useEffect(() => {
    const show = () => {
      onOpenChange(true);
    };
    window.addEventListener(OPEN_HELP, show);
    return () => {
      window.removeEventListener(OPEN_HELP, show);
    };
  }, [onOpenChange]);
  return open ? (
    <ShortcutsSheet
      onClose={() => {
        onOpenChange(false);
      }}
    />
  ) : null;
}

/** The `?` sheet: the registered shortcuts of every page and of this one. Escape, the close button or a click beside it closes it. */
export function ShortcutsSheet({ onClose }: { onClose: () => void }) {
  const sections = sheetSections(useRegisteredShortcuts());
  const closeButton = useRef<HTMLButtonElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    closeButton.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        close.current();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, []);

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
        {sections.map((section) => (
          <SheetSection key={section.title} title={section.title} shortcuts={section.shortcuts} />
        ))}
      </div>
    </div>
  );
}

/** One scope's shortcuts in the sheet: its keys and what each does. */
function SheetSection({ title, shortcuts }: { title: string; shortcuts: readonly Registered[] }) {
  return (
    <section aria-label={title} className="mb-4 last:mb-0">
      <h3 className="mb-1 text-sm font-medium text-ink-muted">{title}</h3>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {shortcuts.map((shortcut) => (
          <div key={shortcut.keys.join(" ")} className="contents">
            <dt className="flex gap-1">
              {keyCaps(shortcut.keys).map((key, index) => (
                <kbd
                  key={`${String(index)}${key}`}
                  className="rounded-sm border bg-card px-1.5 font-mono text-xs"
                >
                  {key}
                </kbd>
              ))}
            </dt>
            <dd>{shortcut.label}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
