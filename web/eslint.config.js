import js from "@eslint/js";
import prettier from "eslint-config-prettier";
import react from "eslint-plugin-react";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import { defineConfig, globalIgnores } from "eslint/config";
import globals from "globals";
import tseslint from "typescript-eslint";

export default defineConfig([
  globalIgnores([
    "dist",
    "playwright-report",
    "test-results",
    "src/api/schema.ts",
    "src/api/limits.ts",
  ]),
  {
    files: ["**/*.{ts,tsx}"],
    extends: [
      js.configs.recommended,
      tseslint.configs.strictTypeChecked,
      tseslint.configs.stylisticTypeChecked,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
      prettier,
    ],
    languageOptions: {
      globals: globals.browser,
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
  },
  {
    // A component defined inside another is a new type at each render: React remounts it, losing its state and its
    // scroll (a code block's sideways scroll reset every second). Define components at module level; a function prop
    // the receiver calls rather than mounts is named render* (`renderRow`, `renderPlot`).
    files: ["**/*.tsx"],
    plugins: { react },
    // "detect" calls an API ESLint 10 removed: the React version web/package.json pins.
    settings: { react: { version: "19.3" } },
    rules: { "react/no-unstable-nested-components": "error" },
  },
  {
    // A test's fixtures never hot-reload: they share the component a test renders with its helpers.
    files: ["**/*.fixtures.tsx"],
    rules: { "react-refresh/only-export-components": "off" },
  },
  {
    // `vi.waitFor` and `vi.waitUntil` give up after 1 s, which no config raises (docs/guides/testing.md, Deterministic).
    files: ["src/**/*.{ts,tsx}"],
    rules: {
      "no-restricted-properties": [
        "error",
        ...["waitFor", "waitUntil"].map((property) => ({
          object: "vi",
          property,
          message: "Use Testing Library's waitFor: src/test/setup.ts sets its limit.",
        })),
      ],
    },
  },
  {
    // docs/ is inert (AGENTS.md): nothing imports it. Path strings that name it are scripts/docs_inert.py's.
    files: ["**/*.{ts,tsx}"],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          patterns: [
            {
              group: ["**/docs/**"],
              message: "The docs folder is inert: move the file next to the code that uses it.",
            },
          ],
        },
      ],
    },
  },
]);
