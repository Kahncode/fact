// /llms.txt (llmstxt.org): the index of the docs for agents, its links in full (src/lib/agent-pages.ts).
import type { APIRoute } from "astro";
import { fileResponse, llms, pages } from "../lib/agent-pages.ts";

export const GET: APIRoute = ({ site }) =>
  fileResponse("llms.txt", llms(pages(), new URL("/", site)));
