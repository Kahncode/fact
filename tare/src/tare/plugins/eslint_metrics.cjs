// tare's ESLint run over a TypeScript or JavaScript project, with tare's own config and never the project's.
//
// node eslint_metrics.cjs <node_modules folder> <project folder> < files.json
//
// The node_modules folder holds the tools installed ahead (eslint, eslint-plugin-sonarjs, @typescript-eslint/parser):
// they load from there, not from the project. stdin is the JSON list of the files to read, relative to the project.
// stdout is one JSON object: each function's cognitive (sonarjs) and cyclomatic (ESLint's `complexity`) complexity,
// the `as` casts and non-null `!` assertions, and the files the parser could not read.
"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { createRequire } = require("node:module");

const [modules, project] = process.argv.slice(2);
const load = createRequire(path.join(path.resolve(modules), "tare.cjs"));
const { ESLint } = load("eslint");
const sonarjs = load("eslint-plugin-sonarjs");
const parser = load("@typescript-eslint/parser");

const isConst = (node) =>
  node.typeAnnotation.type === "TSTypeReference" &&
  node.typeAnnotation.typeName.type === "Identifier" &&
  node.typeAnnotation.typeName.name === "const";

// Rules that report each node they count: every function, every cast (`x as T`, `<T>x`; `as const` is no cast) and
// every non-null assertion.
const tare = {
  rules: {
    functions: {
      meta: { type: "suggestion", schema: [] },
      create: (context) => ({ ":function": (node) => context.report({ node, message: "function" }) }),
    },
    casts: {
      meta: { type: "suggestion", schema: [] },
      create: (context) => {
        const cast = (node) => isConst(node) || context.report({ node, message: "cast" });
        return { TSAsExpression: cast, TSTypeAssertion: cast };
      },
    },
    "non-null": {
      meta: { type: "suggestion", schema: [] },
      create: (context) => ({ TSNonNullExpression: (node) => context.report({ node, message: "non-null" }) }),
    },
  },
};

const NUMBER = {
  "sonarjs/cognitive-complexity": /Complexity from (\d+) to/,
  complexity: /complexity of (\d+)/,
};

async function main() {
  const files = JSON.parse(fs.readFileSync(0, "utf8"));
  const eslint = new ESLint({
    cwd: path.resolve(project),
    overrideConfigFile: true, // the project's eslint.config.* is never read
    allowInlineConfig: false, // its `eslint-disable` comments hide nothing from the count
    errorOnUnmatchedPattern: false,
    warnIgnored: false,
    overrideConfig: [
      {
        files: ["**/*.{ts,tsx,mts,cts,js,jsx,mjs,cjs}"],
        languageOptions: {
          parser,
          ecmaVersion: "latest",
          sourceType: "module",
          parserOptions: { ecmaFeatures: { jsx: true } }, // .js and .jsx; the parser decides from the extension for TS
        },
        linterOptions: { reportUnusedDisableDirectives: "off" },
        plugins: { sonarjs, tare },
        rules: {
          // a threshold of 0 reports every function with its complexity; one of 0 is reported by none
          "sonarjs/cognitive-complexity": ["error", 0],
          complexity: ["error", 0],
          "tare/functions": "error",
          "tare/casts": "error",
          "tare/non-null": "error",
        },
      },
    ],
  });
  const found = { files: 0, functions: 0, cognitive: [], cyclomatic: [], casts: 0, non_null: 0, unparsed: [] };
  const results = files.length ? await eslint.lintFiles(files) : [];
  for (const result of results) {
    found.files += 1;
    for (const message of result.messages) {
      if (message.fatal) {
        found.unparsed.push(path.relative(path.resolve(project), result.filePath).split(path.sep).join("/"));
      } else if (message.ruleId === "tare/functions") {
        found.functions += 1;
      } else if (message.ruleId === "tare/casts") {
        found.casts += 1;
      } else if (message.ruleId === "tare/non-null") {
        found.non_null += 1;
      } else if (message.ruleId in NUMBER) {
        const match = NUMBER[message.ruleId].exec(message.message);
        if (match) {
          found[message.ruleId === "complexity" ? "cyclomatic" : "cognitive"].push(Number(match[1]));
        }
      }
    }
  }
  process.stdout.write(JSON.stringify(found));
}

main().catch((error) => {
  process.stderr.write(String(error && error.stack ? error.stack : error));
  process.exit(1);
});
