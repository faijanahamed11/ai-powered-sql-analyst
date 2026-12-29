// Same-origin /api proxy by default (Vite dev proxy and Vercel production
// rewrite both forward /api/* to the FastAPI backend and preserve cookies).
// Set VITE_API_BASE_URL to an explicit backend origin only for direct access.
const configuredBase = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

export const API_BASE = configuredBase || "/api";

export function apiUrl(path) {
  return `${API_BASE}${path}`;
}
