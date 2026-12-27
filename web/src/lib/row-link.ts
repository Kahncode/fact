import type { MouseEvent } from "react";

// A row or an item that leads where its link marked `data-row-link` leads (`DataTable`, Home's rows): a click elsewhere
// in it follows that link, with the click's modifier keys, while its other links and buttons work on their own, and so
// does a menu one of them opened: a popover inside the row, or a sheet, whose clicks React bubbles here from its portal.

const OWN_CLICKS =
  "a, button, input, select, textarea, label, summary, [role=button], [data-popover]";

/** A click on the row, outside its own links and buttons, follows the row's link. */
export function followRowLink(event: MouseEvent<HTMLElement>) {
  followLink(event, event.ctrlKey);
}

/** A middle click on the row opens its link in a new tab, as a Ctrl-click does. */
export function openRowLinkInNewTab(event: MouseEvent<HTMLElement>) {
  if (event.button === 1) followLink(event, true);
}

function followLink(event: MouseEvent<HTMLElement>, ctrlKey: boolean) {
  const target = event.target as HTMLElement;
  if (event.defaultPrevented || target.closest(OWN_CLICKS)) return;
  if (!event.currentTarget.contains(target)) return; // from a portal: the sheet or its backdrop
  if (window.getSelection()?.toString()) return; // the person is selecting text
  const link = event.currentTarget.querySelector<HTMLElement>("[data-row-link]");
  link?.dispatchEvent(
    new window.MouseEvent("click", {
      bubbles: true,
      cancelable: true,
      ctrlKey,
      metaKey: event.metaKey,
      shiftKey: event.shiftKey,
      altKey: event.altKey,
    }),
  );
}
