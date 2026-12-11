// API client. In dev, Vite proxies /api to Django on :8000. For separate
// hosting, set VITE_API_BASE_URL to the backend origin at build time.
const BASE = import.meta.env.VITE_API_BASE_URL ?? "";

async function request(path, options = {}) {
  const response = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let body = null;
  try {
    body = await response.json();
  } catch {
    /* non-JSON error body */
  }
  if (!response.ok) {
    throw new Error(describeError(body, response.status));
  }
  return body;
}

function describeError(body, status) {
  if (!body) return `Request failed (${status}). Is the backend running?`;
  if (body.detail) return body.detail;
  // DRF field errors: {field: ["message", ...]}
  const messages = Object.entries(body).flatMap(([field, errors]) =>
    (Array.isArray(errors) ? errors : [errors]).map(
      (message) => `${field.replaceAll("_", " ")}: ${message}`,
    ),
  );
  return messages.join(" ") || `Request failed (${status}).`;
}

export function geocode(query, signal) {
  return request(`/api/geocode?q=${encodeURIComponent(query)}`, { signal });
}

export function planRoutes(payload) {
  return request("/api/routes", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchHeatmap(payload) {
  return request("/api/heatmap", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
