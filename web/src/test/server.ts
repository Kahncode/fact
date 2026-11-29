import { createOpenApiHttp } from "openapi-msw";
import { setupServer } from "msw/node";

import type { paths } from "@/api/schema";

// Handlers are typed from the generated schema: a path, parameter or response the API does not have fails `tsc`.
export const http = createOpenApiHttp<paths>({ baseUrl: window.location.origin });

// No default handlers: each test declares the API answers it needs with `server.use(...)`.
export const server = setupServer();
