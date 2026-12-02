import { fireEvent, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { expect } from "vitest";

import { AccessContext, READ_ONLY_HINT } from "@/lib/access";

// The public view in a component test (`@/lib/access`): a page rendered for a viewer who only reads its project, and
// the check that a call to action stays visible but off, saying why in its tooltip.

/** `ui` as a `read` viewer sees it, as the shell hands it down for a public project. */
export function asReader(ui: ReactElement): ReactElement {
  return <AccessContext value="read">{ui}</AccessContext>;
}

/** `control` is shown, disabled, and its focusable wrapper's tooltip says it is a public view. */
export async function expectReadOnly(control: HTMLElement) {
  expect(control).toBeDisabled();
  const target = control.closest<HTMLElement>("[tabindex='0']");
  expect(target).not.toBeNull();
  if (!target) return;
  fireEvent.focus(target);
  const tips = await screen.findAllByRole("tooltip");
  expect(tips.map((tip) => tip.textContent)).toContain(READ_ONLY_HINT);
  fireEvent.blur(target);
  await waitFor(() => {
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });
}
