import { useCallback, useEffect, useRef, useState } from "react";
import CheckpointTable from "./components/CheckpointTable.jsx";
import MapView from "./components/MapView.jsx";
import PlaceInput from "./components/PlaceInput.jsx";
import RouteCard from "./components/RouteCard.jsx";
import { fetchHeatmap, planRoutes } from "./lib/api.js";
import {
  HEAT_MODES,
  RISK_COLORS,
  RISK_LEVELS,
  defaultDeparture,
  formatDateTime,
} from "./lib/format.js";

const LOAD_PRESETS = [24000, 36000, 44000];

/** Which spec load rules are live at this weight, in dispatcher language. */
function activeLoadRule(loadWeight) {
  const weight = Number(loadWeight) || 0;
  if (weight > 40000) {
    return "Active rules: 45–54 mph wind → No Travel, and 35–44 mph wind → Severe at this load. ≥55 mph is No Travel for any load.";
  }
  if (weight > 30000) {
    return "Active rule: 45–54 mph wind escalates to No Travel at this load. ≥55 mph is No Travel for any load.";
  }
  return "Active rule: only ≥55 mph wind is No Travel at this load. Over 30,000 lb, 45–54 mph also becomes No Travel.";
}

const DEFAULT_ORIGIN = {
  label: "Chicago, Cook County, Illinois, United States",
  lat: 41.8781,
  lng: -87.6298,
};
const DEFAULT_DESTINATION = {
  label: "Denver, Denver County, Colorado, United States",
  lat: 39.7392,
  lng: -104.9903,
};

export default function App() {
  const [origin, setOrigin] = useState(DEFAULT_ORIGIN);
  const [destination, setDestination] = useState(DEFAULT_DESTINATION);
  const [departure, setDeparture] = useState(defaultDeparture);
  const [loadWeight, setLoadWeight] = useState(32000);
  const [interval, setIntervalMiles] = useState(25);

  const [result, setResult] = useState(null);
  const [lastSearch, setLastSearch] = useState(null);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const [view, setView] = useState("map"); // "map" | "checkpoints"
  const [heatVisible, setHeatVisible] = useState(false);
  const [heatMode, setHeatMode] = useState("risk");
  const [heatmap, setHeatmap] = useState(null);
  const [heatHour, setHeatHour] = useState(0);
  const [heatPlaying, setHeatPlaying] = useState(false);
  const [heatLoading, setHeatLoading] = useState(false);
  const [heatError, setHeatError] = useState(null);
  const heatCacheRef = useRef(new Map());
  const searchIdRef = useRef(0);

  const search = useCallback(
    async (overrides = {}) => {
      const from = overrides.origin ?? origin;
      const to = overrides.destination ?? destination;
      if (!from || !to) {
        setError("Choose both an origin and a destination from the suggestions.");
        return;
      }
      if (!departure) {
        setError("Choose a departure date and time.");
        return;
      }
      const payload = {
        origin: from,
        destination: to,
        departure_iso: new Date(departure).toISOString(),
        load_weight_lb: Number(loadWeight) || 0,
        sample_interval_miles: interval,
      };
      setLoading(true);
      setError(null);
      try {
        const data = await planRoutes(payload);
        searchIdRef.current += 1;
        heatCacheRef.current.clear();
        setResult(data);
        setLastSearch({ ...payload, origin: from, destination: to });
        setSelectedIndex(data.recommended_route_index);
        setHeatmap(null);
        setHeatHour(0);
        setHeatPlaying(false);
      } catch (err) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    },
    [origin, destination, departure, loadWeight, interval],
  );

  // Auto-run the Chicago -> Denver example so the value is visible at once.
  const autoRanRef = useRef(false);
  useEffect(() => {
    if (autoRanRef.current) return;
    autoRanRef.current = true;
    search();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Fetch heatmap data when the layer is on and the selected route changes.
  useEffect(() => {
    if (!heatVisible || !result || !lastSearch) return;
    const key = `${searchIdRef.current}:${selectedIndex}`;
    const cached = heatCacheRef.current.get(key);
    if (cached) {
      setHeatmap(cached);
      return;
    }
    let cancelled = false;
    setHeatLoading(true);
    setHeatError(null);
    fetchHeatmap({
      geometry: result.routes[selectedIndex].geometry,
      departure_iso: lastSearch.departure_iso,
      load_weight_lb: lastSearch.load_weight_lb,
    })
      .then((data) => {
        heatCacheRef.current.set(key, data);
        if (!cancelled) setHeatmap(data);
      })
      .catch((err) => {
        if (!cancelled) setHeatError(err.message);
      })
      .finally(() => {
        if (!cancelled) setHeatLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [heatVisible, result, lastSearch, selectedIndex]);

  // Play button: advance the forecast hour, looping 0 -> 48.
  useEffect(() => {
    if (!heatPlaying) return undefined;
    const timer = window.setInterval(
      () => setHeatHour((hour) => (hour + 1) % 49),
      550,
    );
    return () => window.clearInterval(timer);
  }, [heatPlaying]);

  function swapPlaces() {
    setOrigin(destination);
    setDestination(origin);
  }

  const routes = result?.routes ?? [];

  return (
    <div className="app">
      <header className="topbar">
        <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true">
          <path
            d="M6 26 C6 14, 14 20, 16 12 C17.5 6, 22 6, 26 6"
            fill="none"
            stroke="currentColor"
            strokeWidth="3"
            strokeLinecap="round"
          />
          <circle cx="6" cy="26" r="3.2" fill="currentColor" />
          <circle cx="26" cy="6" r="3.2" fill="none" stroke="currentColor" strokeWidth="2.4" />
        </svg>
        <div>
          <h1>Weather-Aware Truck Routing</h1>
          <p>
            Routes judged by the weather at each checkpoint when the truck
            actually gets there — for this load, at this departure time.
          </p>
        </div>
      </header>

      <div className="layout">
        <aside className="panel">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              search();
            }}
          >
            <PlaceInput
              id="origin"
              label="Origin"
              place={origin}
              onPlace={setOrigin}
              placeholder="City, address, warehouse…"
            />
            <button
              type="button"
              className="swap-button"
              onClick={swapPlaces}
              aria-label="Swap origin and destination"
            >
              ⇅ Swap
            </button>
            <PlaceInput
              id="destination"
              label="Destination"
              place={destination}
              onPlace={setDestination}
              placeholder="City, address, warehouse…"
            />

            <div className="field-row">
              <div className="field">
                <label htmlFor="departure">Departure</label>
                <input
                  id="departure"
                  type="datetime-local"
                  value={departure}
                  onChange={(event) => setDeparture(event.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="load">Load weight (lb)</label>
                <input
                  id="load"
                  type="number"
                  min="0"
                  max="200000"
                  step="500"
                  value={loadWeight}
                  onChange={(event) => setLoadWeight(event.target.value)}
                />
                <div className="load-presets" role="group" aria-label="Load presets">
                  {LOAD_PRESETS.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      className={
                        Number(loadWeight) === preset ? "chip active" : "chip"
                      }
                      onClick={() => setLoadWeight(preset)}
                    >
                      {preset / 1000}k
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <p className="field-hint active-rule">{activeLoadRule(loadWeight)}</p>

            <div className="field">
              <span className="field-label" id="interval-label">
                Weather checkpoint every
              </span>
              <div className="segmented" role="group" aria-labelledby="interval-label">
                {[10, 25, 50].map((miles) => (
                  <button
                    key={miles}
                    type="button"
                    className={interval === miles ? "active" : ""}
                    onClick={() => setIntervalMiles(miles)}
                  >
                    {miles} mi
                  </button>
                ))}
              </div>
            </div>

            <button type="submit" className="search-button" disabled={loading}>
              {loading ? "Checking routes & weather…" : "Compare routes"}
            </button>
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
          </form>

          {!result && loading && (
            <div className="skeleton" aria-hidden="true">
              <span />
              <span />
              <span />
            </div>
          )}
          {!result && !loading && !error && (
            <p className="empty-state">
              Pick an origin and destination, then compare routes. Each
              option is scored on the weather the truck will meet at every
              checkpoint — not the weather at departure.
            </p>
          )}

          {result && (
            <section className="results">
              <h2>
                {routes.length} route{routes.length === 1 ? "" : "s"} compared
              </h2>
              {routes.map((route, index) => (
                <RouteCard
                  key={index}
                  route={route}
                  index={index}
                  recommended={index === result.recommended_route_index}
                  selected={index === selectedIndex}
                  reasons={result.recommendation_reasons}
                  departureIso={lastSearch.departure_iso}
                  recommendedRoute={routes[result.recommended_route_index]}
                  onSelect={setSelectedIndex}
                />
              ))}
              <p className="field-hint">
                Click a route card or line to inspect its checkpoints.
                Checkpoint weather uses the forecast hour nearest each ETA.
                {routes.length < 3 &&
                  ` The routing service found only ${routes.length} distinct route${routes.length === 1 ? "" : "s"} for this corridor — showing what exists rather than inventing alternatives.`}
                {routes.some((route) => route.route_source === "waypoint") &&
                  " The routing service returned fewer than 3 alternatives, so the extra option was generated via an intermediate corridor waypoint — still a real, drivable route."}
                {result.weather_source === "met-norway" &&
                  " Weather via MET Norway fallback (Open-Meteo limit reached); rain/snow split estimated from temperature."}
              </p>
            </section>
          )}

          <footer className="panel-footer">
            Routing © OpenStreetMap/OSRM · Places © Nominatim · Weather ©
            Open-Meteo. Forecast window: past 7 days to next 15 days. Risk
            rules exactly as specified; recommendation prefers fewest
            No-Travel, then Severe, then High miles, then lowest average
            risk, then fastest.
          </footer>
        </aside>

        <main className="map-wrap">
          <MapView
            routes={routes}
            selectedIndex={selectedIndex}
            onSelectRoute={setSelectedIndex}
            origin={lastSearch?.origin}
            destination={lastSearch?.destination}
            heatmap={heatmap}
            heatHour={heatHour}
            heatVisible={heatVisible}
            heatMode={heatMode}
          />

          {result && (
            <div className="view-toggle" role="tablist" aria-label="View">
              <button
                type="button"
                role="tab"
                aria-selected={view === "map"}
                className={view === "map" ? "active" : ""}
                onClick={() => setView("map")}
              >
                Map
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={view === "checkpoints"}
                className={view === "checkpoints" ? "active" : ""}
                onClick={() => setView("checkpoints")}
              >
                Checkpoints
              </button>
            </div>
          )}

          {result && view === "checkpoints" && (
            <CheckpointTable
              routes={routes}
              selectedIndex={selectedIndex}
              recommendedIndex={result.recommended_route_index}
              onSelectRoute={setSelectedIndex}
            />
          )}

          <div className="legend" aria-label="Risk legend">
            <span className="legend-title">
              {heatVisible && heatMode !== "risk"
                ? `${HEAT_MODES.find((m) => m.id === heatMode)?.label} risk band`
                : "Checkpoint risk"}
            </span>
            {RISK_LEVELS.map((level) => (
              <span key={level}>
                <i style={{ background: RISK_COLORS[level] }} />
                {level}
              </span>
            ))}
          </div>

          <div className="heatmap-controls">
            <label className="heat-toggle">
              <input
                type="checkbox"
                checked={heatVisible}
                onChange={(event) => setHeatVisible(event.target.checked)}
                disabled={!result}
              />
              Corridor weather heatmap
            </label>
            {heatVisible && heatLoading && <span className="heat-status">Loading corridor weather…</span>}
            {heatVisible && heatError && (
              <span className="heat-status error-text">{heatError}</span>
            )}
            {heatVisible && heatmap && (
              <>
                <div className="heat-modes" role="group" aria-label="Heatmap metric">
                  {HEAT_MODES.map((mode) => (
                    <button
                      key={mode.id}
                      type="button"
                      className={heatMode === mode.id ? "active" : ""}
                      aria-pressed={heatMode === mode.id}
                      onClick={() => setHeatMode(mode.id)}
                    >
                      {mode.label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="play-button"
                  onClick={() => setHeatPlaying((playing) => !playing)}
                  aria-label={heatPlaying ? "Pause forecast animation" : "Play forecast animation"}
                >
                  {heatPlaying ? "❚❚" : "▶"}
                </button>
                <input
                  type="range"
                  min="0"
                  max="48"
                  step="1"
                  value={heatHour}
                  onChange={(event) => {
                    setHeatPlaying(false);
                    setHeatHour(Number(event.target.value));
                  }}
                  aria-label="Forecast hour offset"
                />
                <span className="heat-time">
                  +{heatHour}h · {formatDateTime(heatmap.hours[heatHour])}
                </span>
              </>
            )}
          </div>

          {loading && (
            <div className="map-loading">
              <span className="map-loading-dot" aria-hidden="true" />
              Routing &amp; sampling weather…
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
