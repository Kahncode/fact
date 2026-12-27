import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { VersionLine } from "@/components/shell/version-line";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";
import { AGENTS, NO_TELEMETRY } from "@/test/fixtures";

const API_SHA = "a".repeat(40);

function serve() {
  server.use(
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.4.2",
        factory_sha: API_SHA,
        local_factory: false,
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
      }),
    ),
  );
}

test("names the API's fact version and short commit, and the UI's commit only when it differs", async () => {
  serve();
  const { unmount } = renderWithQuery(<VersionLine uiSha={API_SHA} />);
  expect(await screen.findByText("fact 0.4.2 · aaaaaaa")).toBeInTheDocument();
  unmount();

  renderWithQuery(<VersionLine uiSha={"b".repeat(40)} />);
  expect(await screen.findByText("fact 0.4.2 · aaaaaaa · UI bbbbbbb")).toBeInTheDocument();
});
