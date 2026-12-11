import {
  RISK_COLORS,
  RISK_LEVELS,
  ROUTE_COLORS,
  formatArrival,
  formatDuration,
  formatMiles,
} from "../lib/format.js";

const SUMMARY_KEYS = {
  Low: "low_miles",
  Moderate: "moderate_miles",
  High: "high_miles",
  Severe: "severe_miles",
  "No Travel": "no_travel_miles",
};

export default function RouteCard({
  route,
  index,
  recommended,
  selected,
  reasons,
  departureIso,
  recommendedRoute,
  onSelect,
}) {
  const { summary } = route;
  const arrival = formatArrival(
    new Date(
      new Date(departureIso).getTime() + route.duration_seconds * 1000,
    ).toISOString(),
  );
  // How this option compares with the recommendation, in one glance.
  const deltaMiles = recommendedRoute
    ? Math.round(route.distance_miles - recommendedRoute.distance_miles)
    : 0;
  const deltaSeconds = recommendedRoute
    ? route.duration_seconds - recommendedRoute.duration_seconds
    : 0;
  const totalRiskMiles =
    RISK_LEVELS.reduce((sum, level) => sum + summary[SUMMARY_KEYS[level]], 0) || 1;

  return (
    <button
      type="button"
      className={`route-card${selected ? " selected" : ""}`}
      onClick={() => onSelect(index)}
      aria-pressed={selected}
    >
      <span className="route-card-head">
        <span
          className="route-swatch"
          style={{ background: ROUTE_COLORS[index % ROUTE_COLORS.length] }}
        />
        <span className="route-name">
          Route {index + 1}
          {route.name && <small className="route-via">{route.name}</small>}
        </span>
        {recommended && <span className="badge">Recommended</span>}
      </span>

      <span className="route-stats">
        <span>
          <strong>{formatMiles(route.distance_miles)}</strong>
          <small>distance</small>
        </span>
        <span>
          <strong>{formatDuration(route.duration_seconds)}</strong>
          <small>drive time</small>
        </span>
        <span>
          <strong>{arrival.time}</strong>
          <small>arrival · {arrival.day}</small>
        </span>
      </span>

      {!recommended && recommendedRoute && (
        <span className="route-delta">
          {deltaMiles > 0 ? `+${deltaMiles.toLocaleString()} mi` : "same distance"}
          {" · "}
          {deltaSeconds > 60
            ? `+${formatDuration(deltaSeconds)}`
            : deltaSeconds < -60
              ? `−${formatDuration(-deltaSeconds)}`
              : "same drive time"}{" "}
          vs recommended
        </span>
      )}

      {/* Stacked bar: how many miles fall in each risk level. */}
      <span className="risk-bar" aria-hidden="true">
        {RISK_LEVELS.map((level) => {
          const miles = summary[SUMMARY_KEYS[level]];
          if (!miles) return null;
          return (
            <span
              key={level}
              style={{
                width: `${(miles / totalRiskMiles) * 100}%`,
                background: RISK_COLORS[level],
              }}
              title={`${level}: ${Math.round(miles)} mi`}
            />
          );
        })}
      </span>

      <span className="route-risk-line">
        {summary.no_travel_miles > 0 && (
          <span className="risk-flag danger">
            {Math.round(summary.no_travel_miles)} mi No Travel
          </span>
        )}
        {summary.severe_miles > 0 && (
          <span className="risk-flag severe">
            {Math.round(summary.severe_miles)} mi severe
          </span>
        )}
        {summary.high_miles > 0 && (
          <span className="risk-flag high">
            {Math.round(summary.high_miles)} mi high
          </span>
        )}
        {summary.no_travel_miles === 0 &&
          summary.severe_miles === 0 &&
          summary.high_miles === 0 && (
            <span className="risk-flag clear">No high-risk weather</span>
          )}
        <span className="avg-risk">
          avg risk {summary.avg_risk_score.toFixed(2)}/4
        </span>
      </span>

      {recommended && reasons?.length > 0 && (
        <span className="reasons">
          {reasons.map((reason) => (
            <span key={reason}>{reason}</span>
          ))}
        </span>
      )}
    </button>
  );
}
