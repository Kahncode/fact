import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { UpgradeBanner } from "@/components/shell/upgrade-banner";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The banner every page shows while a breaking upgrade holds the factory: work resumes by itself.

const UPGRADE: Schemas["UpgradeHoldOut"] = {
  factory_sha: "b".repeat(40),
  prepared_at: "2026-12-19T10:00:00Z",
  expires_at: "2026-12-19T11:00:00Z",
};

function serve(upgrade: Schemas["UpgradeHoldOut"] | null) {
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({
        auth_class: "user",
        author: "ada",
        factory_admin: false,
        can_invite: false,
        upgrade,
      }),
    ),
  );
}

test("an upgrade holding the factory says that work resumes by itself", async () => {
  serve(UPGRADE);
  renderWithRouter(<UpgradeBanner />);

  expect(await screen.findByRole("status")).toHaveTextContent(
    /fact is upgrading.*resumes by itself/,
  );
});

test("nothing shows while no upgrade holds the factory", async () => {
  serve(null);
  renderWithRouter(<UpgradeBanner />);

  await expect.poll(() => screen.queryByRole("status")).toBeNull();
});
