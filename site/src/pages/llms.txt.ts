// /llms.txt (llmstxt.org): the newest fact version's index of its docs for agents (src/lib/agent-pages.ts).
import type { APIRoute } from "astro";
import { fileResponse, newest, pages } from "../lib/agent-pages.ts";

export const GET: APIRoute = () => fileResponse("llms.txt", pages(newest()).get("llms.txt") ?? "");
