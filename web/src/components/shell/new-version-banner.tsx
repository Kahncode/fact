import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { versionQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";

// The new version's banner: one on every page, under the header, once the API's commit (polled with the version line)
// differs from the first one this page load saw, so a tab learns a deploy happened. It compares with that first commit,
// never with the UI's own (`__FACT_UI_SHA__`), which may never match the API's and would bring the banner back after
// every reload. A built UI only: on the dev server the API restarts on every new commit. It never reloads on its own,
// which could lose a half-written message or form: Reload does, on a click.

export function NewVersionBanner({
  built = import.meta.env.PROD,
  reload = () => {
    window.location.reload();
  },
}: {
  built?: boolean;
  reload?: () => void;
}) {
  const sha = useQuery({ ...versionQuery, enabled: built }).data?.factory_sha;
  const [first, setFirst] = useState<string>();
  if (sha !== undefined && first === undefined) setFirst(sha);
  if (!built || sha === undefined || first === undefined || sha === first) return null;
  return (
    <Callout
      banner
      role="status"
      className="sm:px-6"
      actions={
        <Button size="sm" variant="secondary" onClick={reload}>
          <Icon name="sync" />
          Reload
        </Button>
      }
    >
      A new version of fact is available. Reload to use it.
    </Callout>
  );
}
