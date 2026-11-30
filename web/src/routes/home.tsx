import { ProjectHomeView, UserHomeView } from "@/components/home/home";
import { Page } from "@/components/page";

// Home at `/`, across projects (docs/spec/11-ui-and-notifications.md, Home); your inbox is its own page, `/inbox`.
export function HomePage() {
  return (
    <Page title="Home">
      <UserHomeView />
    </Page>
  );
}

/** A project's Home, its default page. */
export function ProjectHomePage({ project }: { project: string }) {
  return (
    <Page title="Home">
      <ProjectHomeView project={project} />
    </Page>
  );
}
