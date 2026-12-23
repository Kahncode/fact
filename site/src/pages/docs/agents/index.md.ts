// /docs/agents/ (the Worker answers the folder with this file): the newest fact version's index, which links that
// version's pages under /docs/agents/<version>/ (src/lib/agent-pages.ts).
import type { APIRoute } from "astro";
import { fileResponse, newest, pages } from "../../../lib/agent-pages.ts";

export const GET: APIRoute = () => fileResponse("index.md", pages(newest()).get("index.md") ?? "");
