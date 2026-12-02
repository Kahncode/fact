import { useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";

import { Kbd } from "@/components/ui/chip";
import { Dialog } from "@/components/ui/dialog";
import { Heading } from "@/components/ui/heading";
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
  { key: "t", page: "Tasks", across: "Projects" },
  { key: "r", page: "Runs" },
  { key: "n", page: "Insights" },
  { key: "s", page: "Settings" },
];

/**
 * The shortcuts of every page: `g h` goes Home, `g` then another key goes to a page of the current project (across
 * projects outside one), `?` opens the sheet. The sheet itself is shown while `open`.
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

/** The `?` sheet, a `Dialog`: the registered shortcuts of every page and of this one. Escape, the close button or a click beside it closes it. */
export function ShortcutsSheet({ onClose }: { onClose: () => void }) {
  const sections = sheetSections(useRegisteredShortcuts());
  return (
    <Dialog title="Keyboard shortcuts" onClose={onClose}>
      {sections.map((section) => (
        <SheetSection key={section.title} title={section.title} shortcuts={section.shortcuts} />
      ))}
    </Dialog>
  );
}

/** One scope's shortcuts in the sheet: its keys and what each does. */
function SheetSection({ title, shortcuts }: { title: string; shortcuts: readonly Registered[] }) {
  return (
    <section aria-label={title} className="flex flex-col gap-1">
      <Heading level="label">{title}</Heading>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {shortcuts.map((shortcut) => (
          <div key={shortcut.keys.join(" ")} className="contents">
            <dt className="flex gap-1">
              {keyCaps(shortcut.keys).map((key, index) => (
                <Kbd key={`${String(index)}${key}`}>{key}</Kbd>
              ))}
            </dt>
            <dd>{shortcut.label}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
