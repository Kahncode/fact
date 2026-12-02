import { defineCollection } from "astro:content";
import { glob } from "astro/loaders";
import { z } from "astro/zod";

// Page copy, apart from layout: one Markdown or MDX file per block of copy (a landing page section, a page), so a
// rewrite of the copy touches these files only (docs/spec/20-site.md, Content apart from layout). Every file has a
// title; the fields a section reads beyond it (eyebrow, calls to action, notes) are checked by its component's schema
// (src/lib/copy.ts).
const copy = defineCollection({
  loader: glob({ base: "./src/content", pattern: "**/*.{md,mdx}" }),
  schema: z.looseObject({
    title: z.string(),
    description: z.string().optional(),
  }),
});

// Small facts the copy shows (the fact version, figures read from the repository, the page's links): one YAML or
// JSON file each, written by the script that reads them, never typed by hand (links.yaml excepted: it is config).
const data = defineCollection({
  loader: glob({ base: "./src/data", pattern: "**/*.{json,yaml,yml}" }),
  schema: z.record(z.string(), z.union([z.string(), z.number(), z.boolean()])),
});

// The sample data the page's UI re-renders show (a sample day, a sample run, the wall of runs): labelled
// illustrations, not figures, kept apart so no component or copy file types a number.
const samples = defineCollection({
  loader: glob({ base: "./src/samples", pattern: "**/*.{json,yaml,yml}" }),
  schema: z.record(z.string(), z.unknown()),
});

export const collections = { copy, data, samples };
