import { createContext, memo, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components, type Options } from "react-markdown";
import remarkGfm from "remark-gfm";

import { TaskLink } from "@/components/links";
import { MarkdownImage } from "@/components/plan/chat-file";
import { FileView, FullScreenButton } from "@/components/plan/file-view";
import { CopyBox } from "@/components/ui/copy-button";
import { InLinkContext, ReplyContext } from "@/lib/chat-files";
import { remarkTaskKeys } from "@/lib/remark-task-keys";
import { useTaskTextScope } from "@/lib/task-text-scope";
import { cn } from "@/lib/utils";

// Markdown from a tracker (an issue's body), read-only. react-markdown renders no raw HTML, so a body cannot inject
// markup; links open in a new tab. Task keys in its text are task links (`remarkTaskKeys`), in the page's project
// unless `project` names one. It keeps to a reading width (`.reading`) unless its column already bounds it. Its
// headings keep to the type scale below the page's own (h1 18 px, h2 16 px, h3 14 px); code sits on the sunken paper,
// so it themes with the tokens. In an agent's reply (`ReplyContext`), an image is one of its files, or a link.

const STYLES = cn(
  "flex flex-col gap-2 text-sm leading-relaxed",
  "[&_h1]:text-lg [&_h1]:font-semibold [&_h2]:text-base [&_h2]:font-semibold [&_h3]:text-sm [&_h3]:font-semibold",
  "[&_ol]:list-decimal [&_ol]:pl-5 [&_ul]:list-disc [&_ul]:pl-5 [&_li:has(>input)]:list-none",
  "[&_a]:text-sage-ink [&_a]:underline [&_code]:font-mono [&_code]:text-[0.85em]",
  "[&_:not(pre)>code]:rounded-xs [&_:not(pre)>code]:bg-paper-sunken [&_:not(pre)>code]:px-1",
  "[&_pre]:overflow-x-auto [&_pre]:p-2",
  "[&_blockquote]:border-l-2 [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground",
  "[&_table]:text-left [&_td]:border [&_td]:px-2 [&_th]:border [&_th]:px-2",
);

/** A code block with its copy button, which copies the text it shows; in an agent's recorded reply it opens full screen too. */
function CodeBlock({ children }: { children?: ReactNode }) {
  const ref = useRef<HTMLPreElement>(null);
  const reply = useContext(ReplyContext);
  const [opened, setOpened] = useState<string>();
  return (
    <>
      <CopyBox
        text={() => ref.current?.textContent ?? ""}
        label="Copy code"
        className="rounded-md border bg-paper-sunken"
        actions={
          reply &&
          reply !== "streaming" && (
            <FullScreenButton
              of="code"
              onClick={() => {
                setOpened(ref.current?.textContent ?? "");
              }}
            />
          )
        }
      >
        <pre ref={ref}>{children}</pre>
      </CopyBox>
      {opened !== undefined && (
        <FileView
          title="Code"
          shown={{ view: "code", text: opened }}
          onClose={() => {
            setOpened(undefined);
          }}
        />
      )}
    </>
  );
}

/** The project a body's task keys link into, for `TaskKeySpan`, which cannot take it as a prop. */
const LinkProject = createContext<string | undefined>(undefined);

/** A task key `remarkTaskKeys` marked is a task link; any other span stays a span. */
const TaskKeySpan: Components["span"] = ({ node, children }) => {
  const project = useContext(LinkProject);
  const taskKey = node?.properties.dataTaskKey;
  if (typeof taskKey !== "string") return <span>{children}</span>;
  return (
    <TaskLink
      project={project}
      taskKey={taskKey}
      label={typeof children === "string" ? children : undefined}
      inline
    />
  );
};

/**
 * Every renderer at module level: react-markdown uses each as a component type, so a new function per render would
 * remount its element (a code block's sideways scroll reset by the page's one-second clock). What one needs from the
 * page comes through context (`LinkProject`), never a closure.
 */
const COMPONENTS: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer">
      <InLinkContext value={true}>{children}</InLinkContext>
    </a>
  ),
  img: MarkdownImage,
  pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
  span: TaskKeySpan,
};

function MarkdownBody({
  text,
  className,
  reading = true,
  project,
  repo,
}: {
  text: string;
  className?: string;
  /** Cap the lines at a reading width; off where the column is already about that wide. */
  reading?: boolean;
  project?: string | undefined;
  /** The project's task repository, for `owner/repo#12` to read as a task key. */
  repo?: string | undefined;
}) {
  const scope = useTaskTextScope();
  const inProject = project ?? scope.project;
  const taskRepo = repo ?? scope.repo;
  const remarkPlugins = useMemo<Options["remarkPlugins"]>(
    () => [remarkGfm, [remarkTaskKeys, { repo: taskRepo }]],
    [taskRepo],
  );
  return (
    <div className={cn(STYLES, reading && "reading", className)}>
      <LinkProject value={inProject}>
        <ReactMarkdown remarkPlugins={remarkPlugins} components={COMPONENTS}>
          {text}
        </ReactMarkdown>
      </LinkProject>
    </div>
  );
}

/** Memoized: a page that re-renders every second (a running duration) does not parse its markdown again. */
export const Markdown = memo(MarkdownBody);
