import { RISK_COLORS, formatDateTime } from "../lib/format.js";

/** Build a CSV string for one route's checkpoints (pure, client-side). */
export function checkpointsCsv(route, routeLabel) {
  const header = [
    "route",
    "miles_from_start",
    "eta_iso",
    "latitude",
    "longitude",
    "wind_mph",
    "rain_in_hr",
    "snow_in_hr",
    "risk",
    "risk_reason",
    "segment_miles",
  ];
  const escape = (value) => {
    const text = String(value ?? "");
    return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  const rows = route.checkpoints.map((cp) =>
    [
      routeLabel,
      cp.miles_from_start,
      cp.eta_iso,
      cp.lat,
      cp.lng,
      cp.wind_mph,
      cp.rain_in_hr,
      cp.snow_in_hr,
      cp.risk,
      cp.risk_reason ?? "",
      cp.segment_miles,
    ]
      .map(escape)
      .join(","),
  );
  return [header.join(","), ...rows].join("\n") + "\n";
}

function downloadCsv(route, index) {
  const label = route.name
    ? `Route ${index + 1} ${route.name}`
    : `Route ${index + 1}`;
  const blob = new Blob([checkpointsCsv(route, label)], {
    type: "text/csv;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `route-${index + 1}-checkpoints.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

/**
 * Checkpoint table for the selected route: the same data as the map
 * popups, in a form a dispatcher can scan, sort by eye, and export.
 * Per-route tabs switch the selected route (shared with the map/cards).
 */
export default function CheckpointTable({
  routes,
  selectedIndex,
  recommendedIndex,
  onSelectRoute,
}) {
  const route = routes[selectedIndex];
  if (!route) return null;

  return (
    <section className="checkpoint-view" aria-label="Checkpoint table">
      <div className="checkpoint-head">
        <div className="checkpoint-tabs" role="tablist" aria-label="Route">
          {routes.map((candidate, index) => (
            <button
              key={index}
              type="button"
              role="tab"
              aria-selected={index === selectedIndex}
              className={index === selectedIndex ? "active" : ""}
              onClick={() => onSelectRoute(index)}
            >
              Route {index + 1}
              {candidate.name ? ` · ${candidate.name}` : ""}
              {index === recommendedIndex ? " ★" : ""}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="csv-button"
          onClick={() => downloadCsv(route, selectedIndex)}
        >
          ↓ Export CSV
        </button>
      </div>

      <p className="checkpoint-sub">
        {route.checkpoints.length} checkpoints · weather sampled at each
        checkpoint&rsquo;s ETA · ★ = recommended route
      </p>

      <div className="checkpoint-scroll">
        <table className="checkpoint-table">
          <thead>
            <tr>
              <th scope="col">Mile</th>
              <th scope="col">ETA</th>
              <th scope="col">Wind</th>
              <th scope="col">Rain</th>
              <th scope="col">Snow</th>
              <th scope="col">Risk</th>
              <th scope="col">Why</th>
            </tr>
          </thead>
          <tbody>
            {route.checkpoints.map((cp, index) => (
              <tr key={index} className={cp.risk === "Low" ? "" : "flagged"}>
                <td className="num">{Math.round(cp.miles_from_start)}</td>
                <td className="eta">{formatDateTime(cp.eta_iso)}</td>
                <td className="num">{cp.wind_mph} mph</td>
                <td className="num">{cp.rain_in_hr} in/hr</td>
                <td className="num">{cp.snow_in_hr} in/hr</td>
                <td>
                  <span
                    className="risk-pill"
                    style={{ background: RISK_COLORS[cp.risk] }}
                  >
                    {cp.risk}
                  </span>
                </td>
                <td className="why">{cp.risk_reason ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
