import { getCollection, getEntry, render } from "astro:content";
import { z } from "astro/zod";

// Reading the page's copy, links, figures and samples. Components place what these return and type no words, URLs or
// numbers of their own (docs/spec/20-site.md, Content apart from layout).

/** A call to action: its words and where it goes (a key of src/data/links.yaml, or an in-page `#anchor`). */
export const Cta = z.object({
  label: z.string(),
  link: z.string(),
  primary: z.boolean().default(false),
});
export type Cta = z.infer<typeof Cta>;

/** An illustration slot: the file's name under src/assets/illustrations/, its alt text, and what it will show. */
export const IllustrationSlot = z.object({
  name: z.string(),
  alt: z.string(),
  description: z.string(),
});

/** One landing page section's copy (`src/content/landing/<id>.md`): its frontmatter checked by `schema`, its body. */
export async function landing<S extends z.ZodType>(id: string, schema: S) {
  const entry = await getEntry("copy", `landing/${id}`);
  if (!entry) throw new Error(`src/content/landing/${id}.md is missing`);
  const parsed = schema.safeParse(entry.data);
  if (!parsed.success) {
    throw new Error(`src/content/landing/${id}.md: ${z.prettifyError(parsed.error)}`);
  }
  const { Content } = await render(entry);
  return { data: parsed.data, Content };
}

/** The page's links (src/data/links.yaml). */
export async function links(): Promise<Record<string, string>> {
  const entry = await getEntry("data", "links");
  if (!entry) throw new Error("src/data/links.yaml is missing");
  return Object.fromEntries(Object.entries(entry.data).map(([key, value]) => [key, String(value)]));
}

/**
 * Where a link goes: an in-page anchor or a path as it is, else the URL links.yaml gives its key. An empty value (a
 * link not set yet, such as the Discord invite) gives `undefined`, and the button shows disabled.
 */
export function resolve(link: string, all: Record<string, string>): string | undefined {
  if (link.startsWith("#") || link.startsWith("/")) return link;
  if (!(link in all)) throw new Error(`src/data/links.yaml has no "${link}"`);
  const url = all[link];
  return url === "" ? undefined : url;
}

/** The donation links of src/data/links.yaml: one card each on /sponsor, shown once it is set. */
export const DONATION_LINKS = ["github_sponsors", "kofi"] as const;

/**
 * Whether the site asks for sponsors: once any donation link is set. Until then the /sponsor page is not built, and
 * the "Not happy? Fork it." button and the footer link to it are hidden rather than shown disabled.
 */
export function sponsoring(all: Record<string, string>): boolean {
  return DONATION_LINKS.some((key) => Boolean(all[key]));
}

/** Whether a link is left out of the page: the link to /sponsor while no donation link is set. */
export function hidden(link: string, all: Record<string, string>): boolean {
  return link === "sponsor" && !sponsoring(all);
}

/** The figures src/data/facts.json holds (written by scripts/site_facts.py); none when the file does not exist. */
export async function facts(): Promise<Partial<Record<string, string | number>>> {
  // looked up in the collection rather than by `getEntry`, which warns about an entry that does not exist yet
  const entry = (await getCollection("facts")).find(({ id }) => id === "facts");
  return entry?.data ?? {};
}

/** The sample data of the page's UI re-renders (src/samples/landing.yaml), checked by `schema`. */
export async function samples<S extends z.ZodType>(schema: S): Promise<z.infer<S>> {
  const entry = await getEntry("samples", "landing");
  if (!entry) throw new Error("src/samples/landing.yaml is missing");
  return schema.parse(entry.data);
}

/** A copy template with `{name}` slots filled from `values` (a sample count in a hand note). */
export function fill(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (slot, name: string) => {
    const value = values[name];
    if (value === undefined) throw new Error(`No value for ${slot} in "${template}"`);
    return String(value);
  });
}

/** How the pencil marks a title's words (src/scripts/pencil.ts): one underline, a double one, or emphasis ticks. */
export const Doodle = z.enum(["underline", "double", "ticks"]);

/** A title with the words the pencil marks split out: `[before, marked, after]`. */
export function splitMark(title: string, mark: string | undefined): [string, string, string] {
  if (!mark) return [title, "", ""];
  const at = title.indexOf(mark);
  if (at < 0) throw new Error(`"${mark}" is not in "${title}"`);
  return [title.slice(0, at), mark, title.slice(at + mark.length)];
}
