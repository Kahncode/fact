import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { Sketch } from "@/components/sketches";
import { Button } from "@/components/ui/button";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";
import { Heading } from "@/components/ui/heading";

// The user home before there is a project of your own (docs/spec/11-ui-and-notifications.md, Home): creating one is the
// only thing to do, so the page is that button (New project opens the onboarding, which takes it from there). The factory project, always there, does not count.

export function Welcome() {
  return (
    <main
      className={cn(
        "flex flex-col items-center gap-4 py-16 text-center sm:py-24",
        PAGE_CLASSES.narrow,
      )}
    >
      <Sketch name="seedling" className="h-28 w-42" />
      <Heading level="page">Start your first project</Heading>
      <p className="reading text-muted-foreground">
        A project is a GitHub repository fact works on: it reads its issues as tasks and opens pull
        requests for them.
      </p>
      <Button asChild size="lg">
        <Link to="/new/project">
          <Icon name="add" />
          New project
        </Link>
      </Button>
    </main>
  );
}
