// @ts-check
import mdx from "@astrojs/mdx";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig, envField } from "astro/config";

// Static output for Cloudflare Pages (wrangler.jsonc): `pnpm build` writes dist/.
export default defineConfig({
  site: "https://sofact.dev",
  output: "static",
  integrations: [mdx()],
  env: {
    schema: {
      // `production` for the build that goes live: the privacy page then refuses to build without its controller
      // and contact (src/data/links.yaml); anything else shows a marker in their place.
      SITE_ENV: envField.enum({
        context: "server",
        access: "public",
        values: ["development", "production"],
        default: "development",
      }),
    },
  },
  vite: {
    plugins: [tailwindcss()],
  },
});
