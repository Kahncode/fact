import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { sessionHaltQuery } from "@/api/halt-queries";
import { sessionQuery } from "@/api/queries";
import { HaltLine, ReleaseForm } from "@/components/admin/admin-danger-zone";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";

// The halted factory's banner (docs/spec/operations.md, Kill switch): one on every page while the kill switch holds,
// under the header, saying since when, by whom and why; Release, a factory admin's, opens its reason form under it.
// Signed out there is no session to read it from, and nothing to show.

export function HaltBanner() {
  const halt = useQuery(sessionHaltQuery).data;
  const admin = useQuery({ ...sessionQuery, retry: false }).data?.factory_admin === true;
  const [releasing, setReleasing] = useState(false);
  if (!halt) return null;
  return (
    <>
      <Callout
        banner
        tone="error"
        icon="held"
        role="status"
        className="sm:px-6"
        actions={
          admin &&
          !releasing && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setReleasing(true);
              }}
            >
              <Icon name="start" />
              Release
            </Button>
          )
        }
      >
        <HaltLine halt={halt} />
      </Callout>
      {releasing && (
        <div className="border-b px-4 py-3 sm:px-6">
          <ReleaseForm
            onDone={() => {
              setReleasing(false);
            }}
          />
        </div>
      )}
    </>
  );
}
