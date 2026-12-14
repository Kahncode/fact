import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { PencilImage } from "@/components/pencil-image";
import { Heading, Section } from "@/components/ui/heading";

// `/privacy`, the app's privacy notice, outside the app shell like `/login`, which links to it: open signed out too.
// What it says is what fact sends (docs/spec/10-observability.md, Errors, monitors and alerts; Product analytics):
// change one, change the other.

function Points({ children }: { children: ReactNode }) {
  return <ul className="flex list-disc flex-col gap-1.5 pl-5">{children}</ul>;
}

export function PrivacyPage() {
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-2xl flex-col gap-8 px-4 py-10">
      <div className="flex items-center gap-3">
        <PencilImage name="logomark" className="size-10" />
        <Heading level="page">Privacy</Heading>
      </div>
      <p>
        Your work stays in fact. Two services outside it receive something: Sentry gets fact&apos;s
        own errors, PostHog how fact is used. Both keep their data in the EU. A factory without
        their keys sends them nothing, so a factory you host yourself sends nothing unless you set
        them.
      </p>
      <Section id="privacy-never" title="What never leaves fact">
        <Points>
          <li>Your code, diffs, logs and agent transcripts.</li>
          <li>Task titles and bodies, chat messages, instructions and answers.</li>
          <li>Your email address, your tokens and your secrets.</li>
        </Points>
      </Section>
      <Section id="privacy-sentry" title="Sentry: fact's own errors">
        <p>
          When fact&apos;s own code fails in a way it did not expect, Sentry gets the error: its
          type, message and stack trace, the run or request it happened in, and the names of the log
          lines just before it.
        </p>
        <Points>
          <li>
            No request or response bodies, cookies, headers, local variables or email addresses.
          </li>
          <li>Every message goes through fact&apos;s secret scrubber before it leaves.</li>
          <li>
            An error message can still name a task or a file: that is what makes the bug fixable.
          </li>
          <li>
            Runners report fact&apos;s own errors too, never your project&apos;s code or commands.
            Their owner turns that off with{" "}
            <code className="font-mono">sentry.report_errors: false</code>.
          </li>
        </Points>
      </Section>
      <Section id="privacy-posthog" title="PostHog: how fact is used">
        <p>
          fact counts what happens, to see where people get stuck and what keeps them: a project
          registered, a run started or ended, a gate answered, an Inbox item resolved, a task marked
          ready, dropped or released, a chat message sent, a plan committed, a change set merged.
        </p>
        <Points>
          <li>
            Each event carries ids, outcomes, counts and durations: your fact user id (never your
            email) and the project&apos;s id. Never a title, a message, a path or code.
          </li>
          <li>
            The app sends only which page you opened, by its route (
            <code className="font-mono">/projects/:project/runs/:run</code>), never the names in it.
          </li>
          <li>No click tracking, no session replay.</li>
          <li>Signed out, on a public project, you are counted without cookies.</li>
        </Points>
      </Section>
      <Link to="/" className="text-sm font-medium text-sage-ink hover:underline">
        Back to fact
      </Link>
    </main>
  );
}
