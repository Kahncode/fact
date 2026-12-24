// The master mockup (web/design/mockups.html, docs/design/mockups.md) draws every screen in every state: a script it
// does not load, a state that throws or prints `undefined`, or a link to a screen that does not exist fails here.
import { describe, expect, it } from "vitest";

import { prepareServer, serverInstall } from "@/lib/runner-setup";

import page from "../design/mockups.html?raw";

const files = import.meta.glob<string>("../design/mockups/*.js", {
  query: "?raw",
  import: "default",
  eager: true,
});

interface Screen {
  id: string;
  states: string[];
  phone?: unknown;
}
interface Mockup {
  SCREENS: Screen[];
  desktopFrame: (screen: Screen, state: string) => string;
  phoneFrame: (screen: Screen, state: string) => string;
}

const loaded = [...page.matchAll(/<script src="mockups\/([\w-]+\.js)"><\/script>/g)].map(
  (match) => match[1] ?? "",
);

function load(): Mockup {
  const source = loaded
    .filter((name) => name !== "start.js")
    .map((name) => files[`../design/mockups/${name}`] ?? "")
    .join("\n;\n");
  // the page's classic scripts share one scope, as their script tags do; an indirect eval runs them so
  const run = globalThis.eval as (code: string) => Mockup;
  return run(`${source}\n;({ SCREENS, desktopFrame, phoneFrame })`);
}

const mockup = load();
const ids = new Set(mockup.SCREENS.map((screen) => screen.id));

describe("the master mockup", () => {
  it("loads each of its scripts once", () => {
    const present = Object.keys(files).map((path) => path.replace("../design/mockups/", ""));
    expect([...loaded].sort()).toEqual(present.sort());
    expect(new Set(loaded).size).toBe(loaded.length);
  });

  it("names each screen once", () => {
    expect(ids.size).toBe(mockup.SCREENS.length);
  });

  for (const screen of mockup.SCREENS) {
    it(`draws ${screen.id} in each state, at both widths`, () => {
      expect(screen.phone, `${screen.id} has no narrow layout`).toBeTypeOf("function");
      for (const state of screen.states) {
        const html = mockup.desktopFrame(screen, state) + mockup.phoneFrame(screen, state);
        expect(html, `${screen.id}/${state}`).not.toMatch(/undefined|\[object Object\]|NaN/);
        for (const target of html.matchAll(/data-go="([\w-]+)/g))
          expect(ids, `${screen.id}/${state} links to ${target[1] ?? ""}`).toContain(target[1]);
      }
    });
  }

  it("draws a server's commands as the app gives them", () => {
    const screen = mockup.SCREENS.find((each) => each.id === "settings-connect");
    if (!screen) throw new Error("no settings-connect screen");
    const frame = document.createElement("div");
    frame.innerHTML = mockup.desktopFrame(screen, "A Linux server");
    const shown = (label: string) => frame.querySelector(`pre[aria-label="${label}"]`)?.textContent;

    expect(shown("the server setup")).toBe(prepareServer("fact", "docker"));
    const command = shown("the command") ?? "";
    const [install = "", join = ""] = command.split(" &&\n").slice(-2);
    expect(command).toBe(serverInstall("fact", "docker", install, join));
  });
});
