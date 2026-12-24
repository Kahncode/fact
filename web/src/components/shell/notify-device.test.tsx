import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse } from "msw";
import { afterEach, expect, test, vi } from "vitest";

import { NotifyDevice } from "@/components/shell/notify-device";
import { useNotifiedDevice } from "@/lib/notified-device";
import { signOut } from "@/lib/session";
import { fakeBrowser, forgetBrowser, PUBLIC_KEY } from "@/test/device";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

afterEach(() => {
  forgetBrowser();
  vi.restoreAllMocks();
  localStorage.clear();
});

/** The API's devices, by id, each with its endpoint. */
function serveDevices(): Map<number, string> {
  const devices = new Map<number, string>();
  let last = 0;
  server.use(
    http.get("/api/v1/account/push-key", ({ response }) =>
      response(200).json({ public_key: PUBLIC_KEY }),
    ),
    http.post("/api/v1/account/devices", async ({ request, response }) => {
      last += 1;
      devices.set(last, (await request.json()).credentials.endpoint);
      return response(201).json({ id: last });
    }),
    http.put("/api/v1/account/devices/{device_id}", async ({ params, request, response }) => {
      const id = Number(params.device_id);
      if (!devices.has(id)) return response.untyped(new HttpResponse(null, { status: 404 }));
      devices.set(id, (await request.json()).credentials.endpoint);
      return response(200).json({ id });
    }),
    http.delete("/api/v1/account/devices/{device_id}", ({ params, response }) => {
      devices.delete(Number(params.device_id));
      return response(204).empty();
    }),
  );
  return devices;
}

const row = () => screen.findByRole("menuitemcheckbox", { name: "Notify this device" });

async function turnedOn(devices: Map<number, string>) {
  fireEvent.click(await row());
  await waitFor(async () => {
    expect(await row()).toBeChecked();
  });
  expect([...devices.values()]).toEqual(["https://push.test/1"]);
}

test("the switch is off until turned on, which subscribes this browser; turned off, it removes it", async () => {
  const browser = fakeBrowser();
  const devices = serveDevices();
  renderWithRouter(<NotifyDevice />);
  expect(await row()).not.toBeChecked();

  await turnedOn(devices);
  fireEvent.click(await row());
  await waitFor(async () => {
    expect(await row()).not.toBeChecked();
  });
  expect(devices.size).toBe(0);
  await waitFor(() => {
    expect(browser.endpoint).toBeUndefined();
  });
});

test("signing out removes the device", async () => {
  const browser = fakeBrowser();
  const devices = serveDevices();
  server.use(http.post("/api/v1/auth/logout", ({ response }) => response(204).empty()));
  renderWithRouter(<NotifyDevice />);
  await turnedOn(devices);
  const { href, origin } = window.location;
  vi.stubGlobal("location", { href, origin, assign: vi.fn() });

  await signOut();

  expect(devices.size).toBe(0);
  expect(browser.endpoint).toBeUndefined();
});

test("a browser that refuses says so, and subscribes nothing", async () => {
  const browser = fakeBrowser();
  browser.answer = "denied";
  const devices = serveDevices();
  renderWithRouter(<NotifyDevice />);
  fireEvent.click(await row());
  expect(await screen.findByText(/This browser blocks/)).toBeInTheDocument();
  expect(await row()).not.toBeChecked();
  expect(devices.size).toBe(0);
});

test("an iPhone outside the installed app says how to add fact to the Home Screen", async () => {
  serveDevices();
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0)",
  );
  renderWithRouter(<NotifyDevice />);
  expect(await screen.findByText(/Add to Home Screen/)).toBeInTheDocument();
  expect(await row()).toHaveAttribute("aria-disabled", "true");
});

function Visit() {
  useNotifiedDevice(true);
  return <NotifyDevice />;
}

test("a visit subscribes again what the browser or the API lost, and a notification opens its page", async () => {
  const browser = fakeBrowser();
  const devices = serveDevices();
  const first = renderWithRouter(<Visit />);
  await turnedOn(devices);
  first.unmount();

  browser.endpoint = undefined; // the browser dropped its subscription
  const second = renderWithRouter(<Visit />);
  await waitFor(() => {
    expect([...devices]).toEqual([[1, "https://push.test/2"]]);
  });
  second.unmount();

  devices.clear(); // the API forgot it
  const { router } = renderWithRouter(<Visit />);
  await waitFor(() => {
    expect([...devices]).toEqual([[2, "https://push.test/2"]]);
  });

  browser.message({ open: "/projects/demo/inbox?item=2" });
  await waitFor(() => {
    expect(router.state.location.href).toBe("/projects/demo/inbox?item=2");
  });
});
