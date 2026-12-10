// The Vite server (`vite preview` of the built UI) every Playwright worker's browser opens (`playwright.config.ts`
// starts it): one for all workers, each request routed to its worker's seeded API (`fixtures.ts`).
export const WEB_PORT = 5174;
export const WEB_URL = `http://127.0.0.1:${String(WEB_PORT)}`;
