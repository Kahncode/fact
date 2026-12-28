import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { HeaderActions, MoreActions, OutsideSheet } from "@/components/header-actions";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

test("two actions are in view and the rest behind ⋯, which gives the focus back on Escape", () => {
  render(
    <HeaderActions
      actions={<Button>Run now</Button>}
      second={<Button>Chat</Button>}
      more={<Button>Drop</Button>}
    />,
  );
  const names = () => screen.getAllByRole("button").map((each) => each.textContent);
  expect(names()).toEqual(["Run now", "Chat", ""]);

  const more = screen.getByRole("button", { name: "More actions" });
  fireEvent.click(more);
  expect(names()).toEqual(["Run now", "Chat", "", "Drop"]);
  expect(screen.getByRole("button", { name: "Drop" })).toHaveFocus();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(names()).toEqual(["Run now", "Chat", ""]);
  expect(more).toHaveFocus();
});

// The `⋯` menu closes on a pick and stays mounted hidden: what the pick shows after it (its error, its confirmation)
// must show outside it, drawn as itself (its sheet on a narrow window too).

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

test("an action's error behind ⋯ shows once its menu has closed", () => {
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

test("a confirmation opened from ⋯ has a dialog's buttons, not the menu's rows", () => {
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
  // a menu's row spans the menu (`w-full`), a dialog's button its label
  expect(cancel).toBeDefined();
  expect(cancel).not.toHaveClass("w-full");
});
