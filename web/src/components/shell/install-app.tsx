import { MenuItem, MenuSeparator } from "@/components/ui/menu";
import { currentDemo } from "@/lib/demo";
import { promptInstall, useInstallState } from "@/lib/install-app";

// Install fact (docs/spec/notifications.md, On a device), a row of the user menu: it opens the browser's install
// prompt, or says how to add fact to an iPhone's Home Screen. Absent in the installed app, in the demo, and where the
// browser offers no install.

export function InstallApp({ onClose }: { onClose: () => void }) {
  const state = useInstallState();
  if (state === "none" || currentDemo()) return null;
  const byHand = state === "home_screen";
  return (
    <div role="group" className="flex flex-col gap-0.5">
      <MenuSeparator />
      <MenuItem
        icon="install"
        aria-describedby={byHand ? "install-app-how" : undefined}
        aria-disabled={byHand}
        onClick={() => {
          if (byHand) return;
          onClose();
          promptInstall();
        }}
      >
        Install fact
      </MenuItem>
      {byHand && (
        <p id="install-app-how" className="px-2 pb-1.5 text-xs text-muted-foreground">
          Tap Share, then Add to Home Screen.
        </p>
      )}
    </div>
  );
}
