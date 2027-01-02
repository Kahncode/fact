import { useMutation, useQuery } from "@tanstack/react-query";

import { pushKeyQuery } from "@/api/device-queries";
import { MenuItem, MenuSeparator } from "@/components/ui/menu";
import { SwitchTrack } from "@/components/ui/switch";
import {
  turnOffDevice,
  turnOnDevice,
  useDeviceState,
  type DeviceState,
} from "@/lib/notified-device";

// Notify this device (docs/spec/notifications.md, On a device), a row of the user menu: the switch, or why this browser
// has none. Absent where no device can be notified: signed out, on a factory with no session secret.

const WHY_NOT: Partial<Record<DeviceState, string>> = {
  blocked:
    "This browser blocks fact's notifications. Allow them in the browser's settings for this site.",
  home_screen:
    "Here, only an app on the Home Screen can notify you. Tap Share, then Add to Home Screen, and open fact from there.",
  unsupported: "This browser cannot show fact's notifications.",
};

export function NotifyDevice() {
  const { data: publicKey } = useQuery(pushKeyQuery);
  const state = useDeviceState();
  const on = state === "on";
  const turn = useMutation({
    mutationFn: async (key: string) => {
      await (on ? turnOffDevice() : turnOnDevice(key));
    },
  });
  if (!publicKey) return null;
  const why = WHY_NOT[state] ?? turn.error?.message;
  const off = state in WHY_NOT;
  return (
    <div role="group" className="flex flex-col gap-0.5">
      <MenuSeparator />
      <MenuItem
        icon="notify"
        role="menuitemcheckbox"
        aria-checked={on}
        aria-describedby={why ? "notify-device-why" : undefined}
        aria-disabled={off || turn.isPending}
        onClick={() => {
          if (!off && !turn.isPending) turn.mutate(publicKey);
        }}
      >
        Notify this device
        {!off && <SwitchTrack on={on} className="ml-auto" />}
      </MenuItem>
      {why && (
        <p id="notify-device-why" className="px-2 pb-1.5 text-xs text-muted-foreground">
          {why}
        </p>
      )}
    </div>
  );
}
