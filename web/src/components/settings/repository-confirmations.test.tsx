import { fireEvent, screen, waitForElementToBeRemoved, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { RepositoryConfirmations } from "@/components/settings/repository-confirmations";
import { asSignedIn } from "@/test/read-only";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

const REFUSED = "Confirming it needs admin on other/tools on GitHub, which ada does not have";

function serve(calls: string[]) {
  let confirmed = false;
  server.use(
    http.get("/api/v1/projects/{project}/repository-confirmations", ({ response }) => {
      const waiting: Schemas["WaitingRepository"][] = [
        { full_name: "other/tools", role: "tools", can_confirm: false, reason: REFUSED },
      ];
      if (!confirmed) waiting.unshift({ full_name: "acme/lib", role: "lib", can_confirm: true });
      return response(200).json({ waiting });
    }),
    http.post(
      "/api/v1/projects/{project}/repositories/{owner}/{name}/confirm",
      ({ params, response }) => {
        calls.push(`${params.owner}/${params.name}`);
        confirmed = true;
        return response(200).json({ full_name: "acme/lib", confirmed_by: "ada" });
      },
    ),
  );
}

test("each waiting repository has Confirm, off with its reason for one the viewer may not confirm", async () => {
  const calls: string[] = [];
  serve(calls);
  renderWithQuery(asSignedIn("admin", <RepositoryConfirmations project="acme" />));

  const section = await screen.findByRole("region", { name: "Repositories to confirm" });
  const lib = within(section).getByRole("listitem", { name: "acme/lib" });
  const tools = within(section).getByRole("listitem", { name: "other/tools" });
  expect(within(tools).getByRole("button", { name: "Confirm" })).toBeDisabled();
  expect(tools).toHaveTextContent(REFUSED);
  expect(tools).toHaveTextContent(
    "Waits for a project admin who is admin on other/tools on GitHub",
  );

  fireEvent.click(within(lib).getByRole("button", { name: "Confirm" }));

  await waitForElementToBeRemoved(() => screen.queryByRole("listitem", { name: "acme/lib" }));
  expect(screen.getByRole("listitem", { name: "other/tools" })).toBeInTheDocument();
  expect(calls).toEqual(["acme/lib"]);
});
