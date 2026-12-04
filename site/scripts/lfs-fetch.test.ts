// The prebuild's LFS fill against a fake `fetch`: a pointer becomes its object, a file that is not a pointer is left
// alone, and a download that does not match its pointer fails without writing anything.
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { fillPointers } from "./lfs-fetch.ts";

const OBJECT = Buffer.from("RIFF\0\0\0\0WEBPVP8L the mask");
const OID = createHash("sha256").update(OBJECT).digest("hex");

function pointer(oid = OID, size = OBJECT.length): string {
  return `version https://git-lfs.github.com/spec/v1\noid sha256:${oid}\nsize ${String(size)}\n`;
}

/** A fake LFS server: the batch API answers a download URL per object, which serves `served`. */
function server(served: Buffer) {
  const urls: string[] = [];
  const fetcher: typeof fetch = (input, init) => {
    const url = input instanceof Request ? input.url : input.toString();
    urls.push(url);
    if (url.endsWith("/info/lfs/objects/batch")) {
      const body = JSON.parse(init?.body as string) as { objects: { oid: string }[] };
      const objects = body.objects.map(({ oid }) => ({
        oid,
        actions: { download: { href: `https://lfs.example/${oid}` } },
      }));
      return Promise.resolve(Response.json({ objects }));
    }
    return Promise.resolve(new Response(new Uint8Array(served)));
  };
  return { urls, fetcher };
}

function folder(files: Record<string, string | Buffer>): string {
  const dir = mkdtempSync(join(tmpdir(), "lfs-fetch-"));
  for (const [name, content] of Object.entries(files)) writeFileSync(join(dir, name), content);
  return dir;
}

describe("fillPointers", () => {
  it("replaces a pointer with its object and leaves a real file alone", async () => {
    const real = Buffer.from("RIFF\0\0\0\0WEBP already here");
    const dir = folder({ "a-line.webp": pointer(), "b-line.webp": real });
    const { urls, fetcher } = server(OBJECT);

    const filled = await fillPointers(dir, "owner/name", fetcher);

    expect(filled).toEqual([join(dir, "a-line.webp")]);
    expect(readFileSync(join(dir, "a-line.webp"))).toEqual(OBJECT);
    expect(readFileSync(join(dir, "b-line.webp"))).toEqual(real);
    expect(urls).toEqual([
      "https://github.com/owner/name.git/info/lfs/objects/batch",
      `https://lfs.example/${OID}`,
    ]);
  });

  it("downloads nothing when no file is a pointer", async () => {
    const dir = folder({ "a-line.webp": OBJECT });
    const { urls, fetcher } = server(OBJECT);

    expect(await fillPointers(dir, "owner/name", fetcher)).toEqual([]);
    expect(urls).toEqual([]);
  });

  it.each([
    ["size", pointer(OID, OBJECT.length + 1)],
    ["SHA-256", pointer("0".repeat(64))],
  ])("fails and writes nothing when the object's %s does not match", async (_, text) => {
    const dir = folder({ "a-line.webp": text });
    const { fetcher } = server(OBJECT);

    await expect(fillPointers(dir, "owner/name", fetcher)).rejects.toThrow(
      /does not match the pointer/,
    );
    expect(readFileSync(join(dir, "a-line.webp"), "utf8")).toBe(text);
  });

  it("fails on an object the batch API refuses", async () => {
    const dir = folder({ "a-line.webp": pointer() });
    const fetcher: typeof fetch = () =>
      Promise.resolve(
        Response.json({
          objects: [{ oid: OID, error: { code: 404, message: "Object does not exist" } }],
        }),
      );

    await expect(fillPointers(dir, "owner/name", fetcher)).rejects.toThrow(/Object does not exist/);
  });
});
