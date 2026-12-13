import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { RunSummary } from "@/components/run/run-summary";
import { RUN } from "@/routes/run.fixtures";
import { renderWithRouter } from "@/test/render";

// The run's id offers Open in Temporal only when the API gave its link: a factory admin's, with a Temporal UI set.

test("a run with a Temporal link offers Open in Temporal, in a new tab", async () => {
  renderWithRouter(<RunSummary run={RUN} />);
  const link = await screen.findByRole("link", { name: /open in temporal/i });
  expect(link).toHaveAttribute("href", RUN.temporal_url);
  expect(link).toHaveAttribute("target", "_blank");
});

test("a run without one shows its id alone", async () => {
  renderWithRouter(<RunSummary run={{ ...RUN, temporal_url: "" }} />);
  expect(await screen.findByText(RUN.id)).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /open in temporal/i })).not.toBeInTheDocument();
});
