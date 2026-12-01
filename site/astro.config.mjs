// @ts-check
import mdx from "@astrojs/mdx";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "astro/config";

// Static output for Cloudflare Pages (wrangler.jsonc): `pnpm build` writes dist/.
export default defineConfig({
  site: "https://sofact.dev",
  output: "static",
  integrations: [mdx()],
  vite: {
    plugins: [tailwindcss()],
  },
});
