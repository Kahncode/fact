// Writes src/api/limits.ts from api/openapi.json: the `maxLength` of every string field of every request body, the
// longest text the API takes there (longer is refused with a 422). openapi-typescript drops `maxLength`, so the UI's
// fields take their limits from here, never from a number typed again (docs/design/components.md, Components: Field).
// `pnpm gen:api` runs it; `--check` (in `pnpm gen:api:check`) fails while the file is stale.

import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const SPEC = fileURLToPath(new URL("../../api/openapi.json", import.meta.url));
const OUT = fileURLToPath(new URL("../src/api/limits.ts", import.meta.url));

/** The `maxLength` of a string property, `anyOf` a string and null included. */
function maxLength(property) {
  if (typeof property.maxLength === "number" && property.type === "string")
    return property.maxLength;
  const string = property.anyOf?.find((option) => option.type === "string");
  return typeof string?.maxLength === "number" ? string.maxLength : undefined;
}

/** `{ schema: { field: limit } }` for each request body schema with a limited string field, sorted. */
function requestLimits(spec) {
  const names = new Set();
  for (const operations of Object.values(spec.paths)) {
    for (const operation of Object.values(operations)) {
      const schema = operation?.requestBody?.content?.["application/json"]?.schema;
      // an optional body is `anyOf` its model and null
      for (const option of schema ? [schema, ...(schema.anyOf ?? [])] : []) {
        if (option.$ref) names.add(option.$ref.split("/").at(-1));
      }
    }
  }
  const limits = {};
  for (const name of [...names].sort()) {
    const fields = {};
    for (const [field, property] of Object.entries(
      spec.components.schemas[name].properties ?? {},
    )) {
      const max = maxLength(property);
      if (max !== undefined) fields[field] = max;
    }
    if (Object.keys(fields).length > 0) limits[name] = fields;
  }
  return limits;
}

/** A key as TypeScript takes it: quoted unless an identifier (a split schema's `VersionRepositories-Input`). */
function key(name) {
  return /^[A-Za-z_$][\w$]*$/.test(name) ? name : JSON.stringify(name);
}

function render(limits) {
  const lines = Object.entries(limits).map(([name, fields]) => {
    const inner = Object.entries(fields)
      .map(([field, max]) => `${key(field)}: ${String(max)}`)
      .join(", ");
    return `  ${key(name)}: { ${inner} },`;
  });
  return [
    "// Generated from api/openapi.json by `pnpm gen:api` (scripts/gen-limits.mjs): never edit it by hand.",
    "// The longest text each request body's field takes (its `maxLength`): longer is refused with a 422.",
    "",
    "export const LIMITS = {",
    ...lines,
    "} as const;",
    "",
  ].join("\n");
}

const text = render(requestLimits(JSON.parse(readFileSync(SPEC, "utf8"))));
if (process.argv.includes("--check")) {
  let current = "";
  try {
    current = readFileSync(OUT, "utf8");
  } catch {
    // missing: stale
  }
  if (current !== text) {
    console.error("src/api/limits.ts is stale: run `pnpm gen:api`");
    process.exit(1);
  }
} else {
  writeFileSync(OUT, text);
}
