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

// Small facts the copy shows (the page's links and other small config): one YAML or JSON file each. The figures have
// their own collection below, and facts.schema.json is not data.
const data = defineCollection({
  loader: glob({
    base: "./src/data",
    pattern: ["**/*.{json,yaml,yml}", "!facts.json", "!facts.schema.json"],
  }),
  schema: z.record(z.string(), z.union([z.string(), z.number(), z.boolean()])),
});

// The figures read from the repository (src/data/facts.json), written by scripts/site_facts.py and never typed; the
// same shape as src/data/facts.schema.json. A figure that could not be read is absent, never 0, and the page shows
// only the figures present. The public instance's figures (cost per PR, tokens) have room here for when it exists.
const isoDate = z.string().regex(/^\d{4}-\d{2}-\d{2}$/);
const count = z.int().nonnegative();
const facts = defineCollection({
  loader: glob({ base: "./src/data", pattern: "facts.json" }),
  schema: z.strictObject({
    fact_version: z.string(),
    as_of: isoDate,
    first_commit: isoDate.optional(),
    days_since_first_commit: count.optional(),
    commits_on_main: count.optional(),
    merged_pull_requests_by_fact: count.optional(),
    cost_per_pr_usd: z.number().nonnegative().optional(),
    token_spend_usd: z.number().nonnegative().optional(),
    tokens: count.optional(),
  }),
});

// The sample data the page's UI re-renders show (a sample day, a sample run, the wall of runs): labelled
// illustrations, not figures, kept apart so no component or copy file types a number.
const samples = defineCollection({
  loader: glob({ base: "./src/samples", pattern: "**/*.{json,yaml,yml}" }),
  schema: z.record(z.string(), z.unknown()),
});

export const collections = { copy, data, facts, samples };
