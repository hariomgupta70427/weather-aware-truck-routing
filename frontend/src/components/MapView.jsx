import { useEffect, useRef } from "react";
import L from "leaflet";
import {
  RISK_COLORS,
  ROUTE_COLORS,
  formatDateTime,
  formatMiles,
  metricRiskLevel,
} from "../lib/format.js";

const RISK_BY_SCORE = ["Low", "Moderate", "High", "Severe", "No Travel"];

function checkpointPopup(cp) {
  const row = (label, value) =>
    `<span class="cp-row"><span>${label}</span><strong>${value}</strong></span>`;
  return `
    <div class="cp-popup">
      <span class="cp-risk" style="background:${RISK_COLORS[cp.risk]}">${cp.risk} risk</span>
      ${row("Distance", `${formatMiles(cp.miles_from_start)} from start`)}
      ${row("ETA", formatDateTime(cp.eta_iso))}
      ${row("Wind", `${cp.wind_mph} mph`)}
      ${row("Rain", `${cp.rain_in_hr} in/hr`)}
      ${row("Snow", `${cp.snow_in_hr} in/hr`)}
      ${cp.risk_reason ? `<span class="cp-reason">${cp.risk_reason}</span>` : ""}
    </div>`;
}

function endpointIcon(letter, className) {
  return L.divIcon({
    className: `endpoint-marker ${className}`,
    html: `<span>${letter}</span>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  });
}

/**
 * Leaflet map: all route polylines, the selected route's risk checkpoints,
 * A/B endpoints, and the optional corridor heatmap layer.
 */
export default function MapView({
  routes,
  selectedIndex,
  onSelectRoute,
  origin,
  destination,
  heatmap,
  heatHour,
  heatVisible,
  heatMode = "risk",
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const routeLayerRef = useRef(null);
  const heatLayerRef = useRef(null);

  // Create the map once.
  useEffect(() => {
    const map = L.map(containerRef.current, { zoomControl: true }).setView(
      [39.5, -96],
      5,
    );
    // Esri World Street Map: light, labelled, keyless cartography, so
    // the route/risk colours stay the loudest thing on the map. (CARTO's
    // basemaps now watermark without an API key, and
    // tile.openstreetmap.org's usage policy blocks some referrers, so
    // neither is a safe default.) If Esri is unreachable from the
    // viewer's network, fall back once to the German OSM tile server
    // rather than showing a blank map.
    const tiles = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
      {
        maxZoom: 18,
        attribution:
          "Tiles &copy; Esri, HERE, Garmin, FAO, NOAA, USGS &copy; OpenStreetMap contributors",
      },
    ).addTo(map);
    let tileErrors = 0;
    tiles.on("tileerror", () => {
      tileErrors += 1;
      if (tileErrors === 12) {
        map.removeLayer(tiles);
        L.tileLayer("https://tile.openstreetmap.de/{z}/{x}/{y}.png", {
          maxZoom: 18,
          attribution:
            '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        }).addTo(map);
      }
    });
    // Heatmap pane sits under the route lines; a CSS blur turns the
    // coloured corridor circles into a smooth heat field. Coloured
    // circles composite hue-preservingly (green over green stays green),
    // unlike intensity heatmaps where overlapping calm points saturate
    // through the gradient and paint a safe corridor red.
    const heatPane = map.createPane("heatmap");
    heatPane.style.zIndex = 350;
    heatPane.style.filter = "blur(16px) saturate(1.15)";
    heatPane.style.pointerEvents = "none";
    routeLayerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Fit the map to the corridor whenever a new search lands.
  useEffect(() => {
    if (!mapRef.current || !routes?.length) return;
    const bounds = L.latLngBounds(
      routes.flatMap((route) =>
        route.geometry.map(([lng, lat]) => [lat, lng]),
      ),
    );
    mapRef.current.fitBounds(bounds, { padding: [36, 36] });
  }, [routes]);

  // Redraw routes + checkpoints on selection/search change.
  useEffect(() => {
    const layer = routeLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (!routes?.length) return;

    // Muted routes first so the selected route draws on top.
    const order = routes
      .map((_, index) => index)
      .sort((a, b) => (a === selectedIndex ? 1 : 0) - (b === selectedIndex ? 1 : 0));

    for (const index of order) {
      const route = routes[index];
      const selected = index === selectedIndex;
      const latlngs = route.geometry.map(([lng, lat]) => [lat, lng]);
      if (selected) {
        // Pale casing under the selected route lifts it off busy tiles
        // and off the heatmap field.
        L.polyline(latlngs, {
          color: "#fffdf7",
          weight: 10,
          opacity: 0.85,
          interactive: false,
        }).addTo(layer);
      }
      const line = L.polyline(latlngs, {
        color: ROUTE_COLORS[index % ROUTE_COLORS.length],
        weight: selected ? 6 : 4,
        opacity: selected ? 0.95 : 0.5,
      })
        .bindTooltip(
          `Route ${index + 1}${route.name ? ` · ${route.name}` : ""} · ${formatMiles(route.distance_miles)}`,
          { sticky: true },
        )
        .on("click", () => onSelectRoute(index));
      line.addTo(layer);
    }

    // Risk checkpoints for the selected route only — all three routes'
    // markers would bury the map.
    for (const cp of routes[selectedIndex].checkpoints) {
      L.circleMarker([cp.lat, cp.lng], {
        radius: 5.5,
        weight: 2,
        color: heatVisible ? "#0b3d2e" : "#fffdf8",
        fillColor: RISK_COLORS[cp.risk],
        fillOpacity: 1,
      })
        .bindPopup(checkpointPopup(cp))
        .addTo(layer);
    }

    if (origin) {
      L.marker([origin.lat, origin.lng], { icon: endpointIcon("A", "origin") })
        .bindTooltip(origin.label)
        .addTo(layer);
    }
    if (destination) {
      L.marker([destination.lat, destination.lng], {
        icon: endpointIcon("B", "destination"),
      })
        .bindTooltip(destination.label)
        .addTo(layer);
    }
  }, [routes, selectedIndex, origin, destination, onSelectRoute, heatVisible]);

  // Heatmap layer: one blurred circle per corridor point, coloured by
  // that point's risk at the chosen hour. All 49 hours are already in the
  // payload, so slider ticks never hit the network.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (heatLayerRef.current) {
      map.removeLayer(heatLayerRef.current);
      heatLayerRef.current = null;
    }
    if (!heatVisible || !heatmap) return;
    const layer = L.layerGroup();
    // Metric modes re-colour by that metric's own spec band; risk mode
    // uses the server-classified score (worst condition + load rules).
    const metricKey = {
      wind: "wind_mph",
      rain: "rain_in_hr",
      snow: "snow_in_hr",
    }[heatMode];
    for (const point of heatmap.points) {
      const level =
        heatMode === "risk" || !point[metricKey]
          ? RISK_BY_SCORE[point.risk_scores[heatHour] ?? 0]
          : metricRiskLevel(heatMode, point[metricKey][heatHour] ?? 0);
      L.circle([point.lat, point.lng], {
        pane: "heatmap",
        radius: 72000, // ~45 miles, matching the corridor sampling band
        stroke: false,
        fillColor: RISK_COLORS[level],
        fillOpacity: 0.27,
        interactive: false,
      }).addTo(layer);
    }
    layer.addTo(map);
    heatLayerRef.current = layer;
  }, [heatmap, heatHour, heatVisible, heatMode]);

  return <div ref={containerRef} className="map" aria-label="Route map" />;
}
