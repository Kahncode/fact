import { fireEvent, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { expect } from "vitest";

import { AccessContext, READ_ONLY_HINT, type Access } from "@/lib/access";

// Who looks at a page in a component test (`@/lib/access`): an anonymous visitor of a public project, or a signed-in
// person with a role, as the shell hands it down; and the check that a call to action stays visible but off, saying why
// in its tooltip.

/** `ui` as an anonymous visitor of a public project sees it. */
export function asReader(ui: ReactElement): ReactElement {
  return <AccessContext value={{ access: "read", signedIn: false }}>{ui}</AccessContext>;
}

/** `ui` as a signed-in person whose project gives them `access` sees it (`read` a viewer, `write` a member). */
export function asSignedIn(access: Access, ui: ReactElement): ReactElement {
  return <AccessContext value={{ access, signedIn: true }}>{ui}</AccessContext>;
}

/** `control` is shown, disabled, and its focusable wrapper's tooltip says why (`hint`: the public view's by default). */
export async function expectReadOnly(control: HTMLElement, hint = READ_ONLY_HINT) {
  expect(control).toBeDisabled();
  const target = control.closest<HTMLElement>("[tabindex='0']");
  expect(target).not.toBeNull();
  if (!target) return;
  fireEvent.focus(target);
  const tips = await screen.findAllByRole("tooltip");
  expect(tips.map((tip) => tip.textContent)).toContain(hint);
  fireEvent.blur(target);
  await waitFor(() => {
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });
}
