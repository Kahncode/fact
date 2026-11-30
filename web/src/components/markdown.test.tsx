import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { Markdown } from "@/components/markdown";
import { renderWithRouter } from "@/test/render";

test("a task key in markdown's text is a task link, in code or a link it stays as written", async () => {
  renderWithRouter(
    <Markdown
      project="fact"
      text={
        "Depends on gh:Kahncode/fact#12 and Kahncode/fact#13.\n\n`gh:Kahncode/fact#14` [gh:Kahncode/fact#15](https://example.com)"
      }
      repo="Kahncode/fact"
    />,
  );

  const task = await screen.findByRole("link", { name: "gh:Kahncode/fact#12" });
  expect(task).toHaveAttribute("href", "/projects/fact/tasks/gh%3AKahncode%2Ffact%2312");
  expect(
    screen.getByRole("link", { name: "Open gh:Kahncode/fact#12 in the task tracker" }),
  ).toHaveAttribute("href", "https://github.com/Kahncode/fact/issues/12");
  expect(screen.getByRole("link", { name: "Kahncode/fact#13" })).toBeInTheDocument();
  expect(screen.getByText("gh:Kahncode/fact#14").tagName).toBe("CODE");
  expect(screen.getByRole("link", { name: "gh:Kahncode/fact#15" })).toHaveAttribute(
    "href",
    "https://example.com",
  );
});
