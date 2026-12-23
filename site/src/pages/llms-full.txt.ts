// /llms-full.txt: the newest fact version's docs for agents in one file (src/lib/agent-pages.ts).
import type { APIRoute } from "astro";
import { FULL, fileResponse, newest, pages } from "../lib/agent-pages.ts";

export const GET: APIRoute = () => fileResponse(FULL, pages(newest()).get(FULL) ?? "");
