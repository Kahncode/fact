import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";

// A factory problem's way to the factory's own pools (docs/spec/11-ui-and-notifications.md, Factory problems): Admin's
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
