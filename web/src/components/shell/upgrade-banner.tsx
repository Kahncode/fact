import { useQuery } from "@tanstack/react-query";

import { sessionUpgradeQuery } from "@/api/halt-queries";
import { Callout } from "@/components/ui/callout";

// The upgrading factory's banner (docs/spec/upgrades.md, On the hosted factory): one on every page, beside the halt's,
// while a breaking upgrade holds the factory. Nothing new starts meanwhile, and nobody needs to act: the stopped runs'
// tasks start again by themselves once the new version is in place. Signed out there is no session to read it from.

export function UpgradeBanner() {
  const upgrade = useQuery(sessionUpgradeQuery).data;
  if (!upgrade) return null;
  return (
    <Callout banner tone="attention" icon="sync" role="status" className="sm:px-6">
      fact is upgrading to a new version. Work resumes by itself once it is in place.
    </Callout>
  );
}
