import { Page } from "@/components/page";
import { RunnersSection } from "@/components/settings/runner-pools";

/**
 * The factory's Settings page at `/settings` (docs/spec/11-ui-and-notifications.md, Pages and URLs), apart from each
 * project's Settings tab. Sections: Runners (each runner pool with its pool tokens).
 */
export function FactorySettingsPage() {
  return (
    <Page title="Factory settings" width="narrow">
      <RunnersSection />
    </Page>
  );
}
