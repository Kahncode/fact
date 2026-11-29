import createClient from "openapi-fetch";

import type { components, paths } from "@/api/schema";

// The UI's only way to the API: every path, parameter and body is typed from `api/openapi.json`.
// The origin is explicit because tests run outside a browser, where `fetch` refuses relative URLs.
export const api = createClient<paths>({ baseUrl: window.location.origin });

export type Schemas = components["schemas"];
