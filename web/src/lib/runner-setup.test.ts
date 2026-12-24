import { expect, test } from "vitest";

import { prepareServer, serverInstall } from "@/lib/runner-setup";

test("a server of a local pool gets git LFS and no Docker", () => {
  const setup = prepareServer("fact", "local");

  expect(setup).toContain("apt-get install -y curl git git-lfs &&");
  expect(setup).not.toMatch(/docker/i);
  expect(setup).toContain("loginctl enable-linger fact");
  expect(serverInstall("fact", "local", "install", "join")).not.toMatch(/docker/i);
});

test("a server of a docker pool gets rootless Docker, never the docker group", () => {
  const setup = prepareServer("factor", "docker");

  expect(setup).toMatch(/apt-get install .*uidmap dbus-user-session &&/);
  expect(setup).toContain("docker-ce-rootless-extras");
  expect(setup).toContain("/etc/apparmor.d/usr.bin.rootlesskit");
  expect(setup).not.toMatch(/usermod|Delegate|<account>/);
});
