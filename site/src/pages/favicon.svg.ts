// The site's favicon: the logomark drawn as the page draws it (site/DESIGN.md, Logomark), its accent mask filled with
// `--sage` and its line mask with `--ink`, both read from the generated tokens, in one SVG built at build time. The
// masks are framed to the drawing, so each is fitted whole in the square and centred.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { APIRoute } from "astro";
import tokens from "../styles/tokens.css?raw";

const MASKS = join(process.cwd(), "src", "assets", "pencil");
const SIZE = 384;

function token(name: string): string {
  const value = new RegExp(`--${name}:([^;]+);`).exec(tokens)?.[1];
  if (!value) throw new Error(`src/styles/tokens.css has no --${name}`);
  return value.trim();
}

function layer(name: "accent" | "line", fill: string): { mask: string; shape: string } {
  const data = readFileSync(join(MASKS, `logomark-${name}.webp`)).toString("base64");
  const image = `<image href="data:image/webp;base64,${data}" width="${String(SIZE)}" height="${String(SIZE)}" preserveAspectRatio="xMidYMid meet"/>`;
  return {
    mask: `<mask id="${name}" maskUnits="userSpaceOnUse" x="0" y="0" width="${String(SIZE)}" height="${String(SIZE)}">${image}</mask>`,
    shape: `<rect width="${String(SIZE)}" height="${String(SIZE)}" fill="${fill}" mask="url(#${name})"/>`,
  };
}

export const GET: APIRoute = () => {
  const layers = [layer("accent", token("sage")), layer("line", token("ink"))];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${String(SIZE)} ${String(SIZE)}"><defs>${layers.map((l) => l.mask).join("")}</defs>${layers.map((l) => l.shape).join("")}</svg>`;
  return new Response(svg, { headers: { "Content-Type": "image/svg+xml" } });
};
