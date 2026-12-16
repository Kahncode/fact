import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";

// The way to the factory's own pools from a factory problem (docs/spec/11-ui-and-notifications.md, Factory problems) and
// from the factory project's Settings: Admin's
// Pools, where its runners show and are paused, resumed or connected.

export function OpenPools() {
  return (
    <Button size="sm" variant="secondary" asChild>
      <Link to="/admin/pools">
        <Icon name="pools" />
        Open Pools
      </Link>
    </Button>
  );
}
