// Network map: every site with usable coordinates as a point, coloured by the technologies the site carries.
// Points come from the backend already filtered; nothing but the visible map area is requested from the tile server.
import React, { useEffect, useMemo, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { fmt } from "./ui.jsx";

const TILE_URL = import.meta.env.VITE_MAP_TILE_URL || "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = import.meta.env.VITE_MAP_TILE_ATTRIBUTION || "&copy; OpenStreetMap contributors";
// One colour per technology profile, the most common profile first; further profiles share the last colour.
const COLOURS = ["#1e49e2", "#0e9384", "#f79009", "#7a5af8", "#d92d20", "#667085"];
const NOT_STATED = "Technology not stated";

const profile = (point) => (point.technologies.length ? point.technologies.join(" + ") : NOT_STATED);

export default function NetworkMap({ points, onSelect, large = false }) {
  const el = useRef(null);
  const select = useRef(onSelect);
  select.current = onSelect;

  const legend = useMemo(() => {
    const counts = new Map();
    points.forEach((p) => counts.set(profile(p), (counts.get(profile(p)) || 0) + 1));
    return [...counts.entries()].sort((a, b) => b[1] - a[1])
      .map(([label, sites], i) => ({ label, sites, colour: COLOURS[Math.min(i, COLOURS.length - 1)] }));
  }, [points]);

  useEffect(() => {
    if (!points.length) return undefined;
    const map = L.map(el.current, { zoomControl: true, scrollWheelZoom: false, preferCanvas: true });
    L.tileLayer(TILE_URL, { maxZoom: 18, attribution: TILE_ATTRIBUTION }).addTo(map);
    const colour = Object.fromEntries(legend.map((l) => [l.label, l.colour]));
    const renderer = L.canvas({ padding: 0.5 });
    points.forEach((p) => {
      // Names are database text: they go in as text nodes, never as HTML.
      const tip = document.createElement("div");
      [`${p.name || "Unnamed site"} · Site ID ${p.site_id}`, p.region || "Region not stated", profile(p),
        p.asset_count ? `${p.asset_count} equipment records` : "No equipment records"].forEach((line, i) => {
        const row = document.createElement(i === 0 ? "b" : "div");
        row.textContent = line;
        tip.appendChild(row);
      });
      const marker = L.circleMarker([p.latitude, p.longitude], {
        renderer, radius: 5, weight: 1, color: "#fff", fillColor: colour[profile(p)], fillOpacity: 0.9
      }).bindTooltip(tip).addTo(map);
      marker.on("click", () => select.current && select.current(p.id));
    });
    map.fitBounds(L.latLngBounds(points.map((p) => [p.latitude, p.longitude])), { padding: [18, 18], maxZoom: 13 });
    return () => map.remove();
  }, [points, legend]);

  if (!points.length) {
    return <div className="empty-state"><b>No site to show on the map</b><p>No site that matches has usable coordinates.</p></div>;
  }
  return (
    <>
      <div ref={el} className={`ni-map ${large ? "is-large" : ""}`} role="region" aria-label="Network map" />
      <div className="ni-legend" aria-label="Map legend">
        {legend.map((l) => <span key={l.label}><i style={{ background: l.colour }} />{l.label} <b>{fmt(l.sites)}</b></span>)}
      </div>
    </>
  );
}
