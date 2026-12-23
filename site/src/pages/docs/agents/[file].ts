// /docs/agents/<file>: every page of the docs for agents, its index.md included (src/lib/agent-pages.ts).
import type { APIRoute, GetStaticPaths } from "astro";
import { fileResponse, pages } from "../../../lib/agent-pages.ts";

export const getStaticPaths = (() =>
  [...pages()].map(([file, text]) => ({
    params: { file },
    props: { text },
  }))) satisfies GetStaticPaths;

export const GET: APIRoute<{ text: string }> = ({ params, props }) =>
  fileResponse(params.file ?? "", props.text);
