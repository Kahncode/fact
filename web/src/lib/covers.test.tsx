import { useNavigate } from "@tanstack/react-router";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, test, vi } from "vitest";

import { Dialog } from "@/components/ui/dialog";
import { Sheet } from "@/components/ui/sheet";
import { renderInBrowser } from "@/test/render";

// What covers the page has an entry of its own in the browser's history, here jsdom's: Back closes it, and closed any
// other way it leaves none.

function Page() {
  const [open, setOpen] = useState<"dialog" | "sheet">();
  const navigate = useNavigate();
  const close = () => {
    setOpen(undefined);
  };
  return (
    <>
      <button
        onClick={() => {
          setOpen("dialog");
        }}
      >
        Open dialog
      </button>
      <button
        onClick={() => {
          setOpen("sheet");
        }}
      >
        Open sheet
      </button>
      {open === "dialog" && (
        <Dialog title="Cover" onClose={close}>
          Text
        </Dialog>
      )}
      <Sheet open={open === "sheet"} onClose={close} label="Cover">
        <button onClick={close}>Close</button>
        <button
          onClick={() => {
            setOpen("dialog");
          }}
        >
          Ask first
        </button>
        <button
          onClick={() => {
            close();
            void navigate({ href: "/next" });
          }}
        >
          Go on
        </button>
        <button onClick={() => void navigate({ href: "/page?filter=on", replace: true })}>
          Filter
        </button>
      </Sheet>
    </>
  );
}

let end = () => undefined as unknown;
afterEach(() => {
  end();
  vi.restoreAllMocks();
});

async function openPage(cover: "dialog" | "sheet") {
  const { router, history } = renderInBrowser(<Page />);
  end = () => {
    history.destroy();
  };
  fireEvent.click(await screen.findByRole("button", { name: `Open ${cover}` }));
  await covered(1);
  return router;
}

function press(name: string) {
  fireEvent.click(screen.getByRole("button", { name }));
}

/** The browser is on an entry with `count` covers over its page. */
async function covered(count: number) {
  await waitFor(() => {
    expect((window.history.state as { covers?: number }).covers ?? 0).toBe(count);
  });
}

async function backTo(path: string) {
  window.history.back();
  await waitFor(() => {
    expect(window.location.pathname).toBe(path);
  });
}

test.each(["dialog", "sheet"] as const)(
  "Back closes a %s and leaves the page where it was scrolled",
  async (cover) => {
    const router = await openPage(cover);
    const scrolled = vi.spyOn(window, "scrollTo");

    window.history.back();

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(router.state.location.pathname).toBe("/page");
    expect(scrolled).not.toHaveBeenCalled();
    await backTo("/before");
  },
);

test.each(["dialog", "sheet"] as const)(
  "a %s closed by its own button leaves no entry behind",
  async (cover) => {
    await openPage(cover);

    press("Close");

    await covered(0);
    expect(window.location.pathname).toBe("/page");
    await backTo("/before");
  },
);

test("a dialog opened from a sheet takes over its entry", async () => {
  await openPage("sheet");
  press("Ask first");
  expect(await screen.findByText("Text")).toBeInTheDocument();
  await covered(1);

  window.history.back();

  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  await covered(0);
  await backTo("/before");
});

test("a page opened from a sheet has the sheet's page just before it", async () => {
  const router = await openPage("sheet");
  press("Go on");
  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/next");
  });

  await backTo("/page");
  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/page");
  });
  await covered(0);
  await backTo("/before");
});

test("a sheet that changes the page's address stays open, and Back closes it with the change kept", async () => {
  const router = await openPage("sheet");
  press("Filter");
  await waitFor(() => {
    expect(router.state.location.searchStr).toBe("?filter=on");
  });
  await covered(1);

  window.history.back();

  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  expect(window.location.search).toBe("?filter=on");
  await backTo("/before");
});
