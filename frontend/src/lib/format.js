export const RISK_LEVELS = ["Low", "Moderate", "High", "Severe", "No Travel"];

export const RISK_COLORS = {
  Low: "#2e9e62",
  Moderate: "#d9a400",
  High: "#e07b24",
  Severe: "#d63a2f",
  "No Travel": "#6e130d",
};

export const ROUTE_COLORS = ["#0e7c6b", "#46617d", "#a86f14"];

/**
 * Single-metric risk bands, mirroring the backend spec tables
 * (backend/routing_api/services/risk.py). Used only to colour the
 * heatmap when viewing one metric at a time; the authoritative
 * classification (worst condition + load rules) stays server-side.
 */
export function metricRiskLevel(mode, value) {
  const bands = {
    wind: [25, 35, 45, 55],
    rain: [0.1, 0.25, 0.5, 1.0],
    snow: [0.5, 1.0, 2.0, 3.0],
  }[mode];
  if (!bands) return "Low";
  // Wind bands are half-open ([25,35) is Moderate). Rain/snow bands
  // close at the top (0.25 in/hr rain is still Moderate, 1.00 is Severe
  // not No Travel). Matches the backend exactly.
  let score = 0;
  bands.forEach((threshold, index) => {
    const crossed =
      mode === "wind" || index === 0
        ? value >= threshold
        : value > threshold;
    if (crossed) score = index + 1;
  });
  return RISK_LEVELS[score];
}

export const HEAT_MODES = [
  { id: "risk", label: "Risk" },
  { id: "wind", label: "Wind" },
  { id: "rain", label: "Rain" },
  { id: "snow", label: "Snow" },
];

export function formatDuration(seconds) {
  const totalMinutes = Math.floor(seconds / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return hours ? `${hours}h ${String(minutes).padStart(2, "0")}m` : `${minutes}m`;
}

export function formatDateTime(iso) {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** Arrival as { time: "1:44 AM", day: "Sun, Dec 13" } for stat blocks. */
export function formatArrival(iso) {
  const date = new Date(iso);
  return {
    time: date.toLocaleTimeString(undefined, {
      hour: "numeric",
      minute: "2-digit",
    }),
    day: date.toLocaleDateString(undefined, {
      weekday: "short",
      month: "short",
      day: "numeric",
    }),
  };
}

export function formatMiles(miles) {
  return `${Math.round(miles).toLocaleString()} mi`;
}

/** "Chicago, Cook County, Illinois, United States" -> "Chicago, Illinois" */
export function shortLabel(label = "") {
  const parts = label.split(",").map((part) => part.trim());
  if (parts.length <= 2) return label;
  return `${parts[0]}, ${parts[parts.length - 2]}`;
}

/** Value for a datetime-local input: tomorrow 08:00 local time. */
export function defaultDeparture() {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  date.setHours(8, 0, 0, 0);
  const pad = (n) => String(n).padStart(2, "0");
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  );
}
