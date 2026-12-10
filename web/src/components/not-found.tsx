import { Page } from "@/components/page";
import { Empty } from "@/components/states";

// The page for a URL with nothing behind it, or one the viewer may not open (Admin's pages for anyone but a factory
// admin): the same answer, so it says nothing of what is there.

export function NotFoundPage() {
  return (
    <Page title="Not found" width="narrow">
      <Empty title="There is no page here" sketch="signpost" size="page">
        Wrong turn?
      </Empty>
    </Page>
  );
}
