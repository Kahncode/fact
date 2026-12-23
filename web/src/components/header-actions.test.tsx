import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { MoreActions, OutsideSheet } from "@/components/header-actions";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

// The `⋯` sheet closes on a pick and stays mounted hidden: what the pick shows after it (its error, its confirmation)
// must show outside it, drawn as itself.

function FailingAction() {
  const [failed, setFailed] = useState(false);
  return (
    <>
      <Button
        onClick={() => {
          setFailed(true);
        }}
      >
        Mark ready
      </Button>
      {failed && (
        <OutsideSheet>
          <p role="alert">Could not mark it ready</p>
        </OutsideSheet>
      )}
    </>
  );
}

test("an action's error in the ⋯ sheet shows once the sheet has closed", () => {
  render(
    <MoreActions>
      <FailingAction />
    </MoreActions>,
  );
  fireEvent.click(screen.getByRole("button", { name: "More actions" }));
  fireEvent.click(screen.getByRole("button", { name: "Mark ready" }));

  expect(screen.queryByRole("dialog", { name: "More actions" })).toBeNull();
  expect(screen.getByRole("alert")).toHaveTextContent("Could not mark it ready");
});

function ConfirmingAction() {
  const [confirming, setConfirming] = useState(false);
  return (
    <>
      <Button
        onClick={() => {
          setConfirming(true);
        }}
      >
        Discard draft
      </Button>
      {confirming && (
        <ConfirmDialog
          question="Discard this draft?"
          deletes="the draft"
          stays="the task"
          action="Discard draft"
          onConfirm={() => undefined}
          onCancel={() => undefined}
        />
      )}
    </>
  );
}

test("a confirmation opened from the ⋯ sheet has a dialog's buttons, not the sheet's rows", () => {
  render(
    <MoreActions>
      <ConfirmingAction />
    </MoreActions>,
  );
  fireEvent.click(screen.getByRole("button", { name: "More actions" }));
  fireEvent.click(screen.getByRole("button", { name: "Discard draft" }));

  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  const cancel = Array.from(confirm.querySelectorAll("button")).find(
    (button) => button.textContent === "Cancel",
  );
  // a sheet's row spans the sheet (`w-full`), a dialog's button its label
  expect(cancel).toBeDefined();
  expect(cancel).not.toHaveClass("w-full");
});
