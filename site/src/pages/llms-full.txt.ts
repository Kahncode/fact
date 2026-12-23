// /llms-full.txt: the docs for agents in one file (src/lib/agent-pages.ts).
import type { APIRoute } from "astro";
import { fileResponse, llmsFull, pages } from "../lib/agent-pages.ts";

export const GET: APIRoute = () => fileResponse("llms-full.txt", llmsFull(pages()));
