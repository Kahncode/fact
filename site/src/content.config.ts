import { defineCollection } from "astro:content";
import { glob } from "astro/loaders";
import { z } from "astro/zod";

// Page copy, apart from layout: one Markdown or MDX file per block of copy (a landing page section, a page), so a
// rewrite of the copy touches these files only (docs/spec/20-site.md, Content apart from layout).
const copy = defineCollection({
  loader: glob({ base: "./src/content", pattern: "**/*.{md,mdx}" }),
  schema: z.object({
    title: z.string(),
    description: z.string().optional(),
  }),
});

// Small facts the copy shows (the fact version, figures read from the repository): one YAML or JSON file each,
// written by the script that reads them, never typed by hand.
const data = defineCollection({
  loader: glob({ base: "./src/data", pattern: "**/*.{json,yaml,yml}" }),
  schema: z.record(z.string(), z.union([z.string(), z.number(), z.boolean()])),
});

export const collections = { copy, data };
