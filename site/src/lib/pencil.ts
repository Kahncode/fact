// The site's generated pencil images (docs/design/pencil-images.md, Pencil images): each is two masks in
// src/assets/pencil/, `<name>-line.webp` and `<name>-accent.webp`, written from its source in brand/pencil/ by
// scripts/pencil_masks.py, framed to the drawing.
import type { ImageMetadata } from "astro";

const files = import.meta.glob<ImageMetadata>("../assets/pencil/*.webp", {
  eager: true,
  import: "default",
});

/** An image's two masks, the URLs the build gives them, and their size; undefined until both are committed. */
export interface PencilMasks {
  line: string;
  accent: string;
  width: number;
  height: number;
}

export function pencilMasks(name: string): PencilMasks | undefined {
  const line = files[`../assets/pencil/${name}-line.webp`];
  const accent = files[`../assets/pencil/${name}-accent.webp`];
  return line && accent
    ? { line: line.src, accent: accent.src, width: line.width, height: line.height }
    : undefined;
}
