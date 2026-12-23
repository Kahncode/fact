// /docs/agents/<version>/<file>: every file of every version's docs for agents (src/lib/agent-pages.ts), so a URL
// naming a version keeps its pages once published.
import type { APIRoute, GetStaticPaths } from "astro";
import { fileResponse, pages, versions } from "../../../../lib/agent-pages.ts";

export const getStaticPaths = (() =>
  versions().flatMap((version) =>
    [...pages(version)].map(([file, text]) => ({ params: { version, file }, props: { text } })),
  )) satisfies GetStaticPaths;

export const GET: APIRoute<{ text: string }> = ({ params, props }) =>
  fileResponse(params.file ?? "", props.text);
