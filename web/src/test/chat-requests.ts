import { http } from "@/test/server";

/** A chat whose agent asks for nothing and did nothing in fact: what a chat's page reads in every other test. */
export const noRequests = http.get("/api/v1/runs/{run_id}/chat/requests", ({ response }) =>
  response(200).json({ allow_all: false, asks: [], acts: [] }),
);
