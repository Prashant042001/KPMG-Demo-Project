// Site Details: everything stored for one site, its map position, and its equipment by infrastructure category.
import React, { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { AlertTriangle, ArrowLeft, FileSpreadsheet, Layers, MapPin, RadioTower } from "lucide-react";
import { getIssues, getSite, getSiteAssets } from "./inventoryApi.js";
import AssetDetails from "./AssetDetails.jsx";
import { Badge, COORDINATE_STATUS, LoadState, Missing, SourceRef, Value, Verified, fmt, useLoad, words } from "./ui.jsx";

// Map tiles: only the visible map area is requested from the tile server; no site data is sent.
const TILE_URL = import.meta.env.VITE_MAP_TILE_URL || "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = import.meta.env.VITE_MAP_TILE_ATTRIBUTION || "&copy; OpenStreetMap contributors";

function SiteMap({ latitude, longitude, label }) {
  const el = useRef(null);
  useEffect(() => {
    const map = L.map(el.current, { zoomControl: true, scrollWheelZoom: false }).setView([latitude, longitude], 12);
    L.tileLayer(TILE_URL, { maxZoom: 18, attribution: TILE_ATTRIBUTION }).addTo(map);
    // The name is database text: it goes in as a text node, never as HTML.
    const name = document.createElement("span");
    name.textContent = label;
    L.circleMarker([latitude, longitude], { radius: 9, weight: 3, color: "#fff", fillColor: "#00338d", fillOpacity: 1 })
      .bindTooltip(name).addTo(map);
    return () => map.remove();
  }, [latitude, longitude, label]);
  return <div ref={el} className="ni-map" role="region" aria-label="Site location" />;
}

function Rows({ rows }) {
  return (
    <table className="kv-table">
      <tbody>{rows.map(([label, value]) => <tr key={label}><th>{label}</th><td>{value}</td></tr>)}</tbody>
    </table>
  );
}

function Equipment({ site }) {
  const [category, setCategory] = useState("");
  const [assetId, setAssetId] = useState(null);
  const { data, error, loading } = useLoad(() => getSiteAssets(site.id, { category }), [site.id, category]);
  const rows = data?.items || [];
  const choose = (code) => {
    setCategory(code);
    setAssetId(null);
  };

  return (
    <section className="card">
      <div className="card-head">
        <div><h2><Layers size={15} /> Equipment</h2><p>Records of this site only. Select a category, then an asset for its details.</p></div>
      </div>
      <div className="filter-chips" role="tablist" aria-label="Infrastructure category">
        <button type="button" role="tab" aria-selected={category === ""} className={`chip ${category === "" ? "is-active" : ""}`} onClick={() => choose("")}>
          All <span className="chip-count">{fmt(site.asset_count)}</span>
        </button>
        {site.categories.map((c) => (
          <button type="button" key={c.code} role="tab" aria-selected={category === c.code} className={`chip ${category === c.code ? "is-active" : ""}`} onClick={() => choose(c.code)}>
            {c.name} <span className="chip-count">{fmt(c.assets)}</span>
          </button>
        ))}
      </div>

      <LoadState error={error} loading={loading}>
        {data && (
          <div className="table-scroll">
            <table className="results-table ni-table">
              <thead>
                <tr><th>Asset code</th><th>Equipment type</th><th>Category</th><th>Manufacturer</th><th>Model</th><th>Status</th><th>Specifications</th><th>Verification</th></tr>
              </thead>
              <tbody>
                {rows.map((a) => (
                  <tr key={a.id} className={`is-clickable ${a.id === assetId ? "is-selected" : ""}`} onClick={() => setAssetId(a.id)}>
                    <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); setAssetId(a.id); }}>{a.asset_code}</button></td>
                    <td className="strong">{a.equipment_type.name}</td>
                    <td>{a.category.name}</td>
                    <td><Value value={a.manufacturer} /></td>
                    <td><Value value={a.model} /></td>
                    <td>{a.status ? words(a.status) : <Missing />}</td>
                    <td>{a.specifications_recorded} of {a.specifications_defined} recorded</td>
                    <td><Verified verified={a.is_verified} /></td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr><td colSpan={8} className="empty-row">
                    {category ? "No equipment of this category is recorded for this site." : "No equipment is recorded for this site."} This does not mean the site has none: the source holds no record.
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </LoadState>
      {data && data.matching > rows.length && <p className="ni-note">Showing the first {rows.length} of {fmt(data.matching)} assets.</p>}
      {assetId && <AssetDetails assetId={assetId} onClose={() => setAssetId(null)} />}
    </section>
  );
}

function SiteIssues({ siteId, counts }) {
  const { data, error, loading } = useLoad(() => getIssues({ siteId, pageSize: 50 }), [siteId]);
  if (!counts.review && !counts.notice) return <p className="ni-note">No open import issues are linked to this site.</p>;
  return (
    <LoadState error={error} loading={loading}>
      {data && (
        <div className="table-scroll">
          <table className="results-table ni-table">
            <thead><tr><th>Kind</th><th>Issue</th><th>Source</th><th>Explanation</th></tr></thead>
            <tbody>
              {data.items.map((i) => (
                <tr key={i.id}>
                  <td>{i.severity === "review" ? <Badge tone="warn">Needs a decision</Badge> : <Badge tone="neutral">Notice</Badge>}</td>
                  <td className="strong">{words(i.code)}</td>
                  <td><SourceRef source={i.source} /></td>
                  <td className="wrap">{i.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </LoadState>
  );
}

export default function SiteDetails({ siteId, onBack }) {
  const { data: site, error, loading } = useLoad(() => getSite(siteId), [siteId]);

  const back = <button type="button" className="button button-outline button-sm ni-back" onClick={onBack}><ArrowLeft size={13} /> All sites</button>;
  if (!site) {
    return <>{back}<LoadState loading={loading} error={error} /></>;
  }

  const gps = site.coordinates;
  const [tone, statusLabel] = COORDINATE_STATUS[gps.status] || ["neutral", "No coordinates"];
  const quality = site.data_quality;
  const extra = [...Object.entries(site.attributes), ...Object.entries(site.external_ids)];

  return (
    <>
      {back}
      <div className="ni-head">
        <h2>{site.name || <Missing text="Unnamed site" />}</h2>
        <span className="ni-id">Site ID {site.site_id}</span>
        <Verified verified={site.verification.is_verified} />
        {quality.open_issues.review > 0 && <Badge tone="warn">{quality.open_issues.review} needing a decision</Badge>}
        {quality.open_issues.notice > 0 && <Badge tone="neutral">{quality.open_issues.notice} notices</Badge>}
      </div>

      <div className="ni-split">
        <section className="card">
          <div className="card-head"><div><h2><RadioTower size={15} /> Site information</h2></div></div>
          <Rows rows={[
            ["Site ID", site.site_id],
            ["Site name", <Value value={site.name} />],
            ["Operator", site.operator.name],
            ["Region / district", <Value value={site.region} />],
            ["Locality", <Value value={site.locality} />],
            ["Address", <Value value={site.address} />],
            ["Site type", <Value value={site.site_type} />],
            ["Structure type", <Value value={site.structure_type} />],
            ["Operational status", site.status ? words(site.status) : <Missing />],
            ["Technologies", site.technologies.length ? <span className="ni-tech">{site.technologies.map((t) => <span key={t}>{t}</span>)}</span> : <Missing />],
            ["Antennas reported", site.antenna_count === null ? <Missing /> : <>{site.antenna_count} <span className="ni-missing">(site figure as reported; no antenna records)</span></>],
            ...extra.map(([key, value]) => [words(key), <Value value={value} />])
          ]} />
          {site.reported_absent.length > 0 && (
            <p className="ni-note">The source states this site has no: {site.reported_absent.map((t) => t.name).join(", ")}.</p>
          )}
        </section>

        <section className="card">
          <div className="card-head">
            <div><h2><MapPin size={15} /> Location</h2></div>
            <Badge tone={tone}>{statusLabel}</Badge>
          </div>
          {gps.latitude !== null
            ? <SiteMap latitude={gps.latitude} longitude={gps.longitude} label={site.name || site.site_id} />
            : <div className="empty-state"><b>Not shown on the map</b><p>The coordinates in the source could not be validated, so no position is used for this site.</p></div>}
          <Rows rows={[
            ["Latitude used", <Value value={gps.latitude} />],
            ["Longitude used", <Value value={gps.longitude} />],
            ["Latitude in source", <Value value={gps.source_latitude} />],
            ["Longitude in source", <Value value={gps.source_longitude} />]
          ]} />
          {gps.status === "corrected" && (
            <div className="notice"><AlertTriangle size={15} /><span><b>Coordinates corrected</b>Latitude and longitude are exchanged in the source. The exchanged values are used; the source values are kept above.</span></div>
          )}
        </section>
      </div>

      <Equipment site={site} />

      <section className="card">
        <div className="card-head"><div><h2><FileSpreadsheet size={15} /> Source and data quality</h2><p>Where this record came from and what is still open on it.</p></div></div>
        <Rows rows={[
          ["Source", <SourceRef source={site.source} />],
          ["Verification", site.verification.is_verified ? `Verified${site.verification.verified_at ? ` on ${site.verification.verified_at.slice(0, 10)}` : ""}` : "Not verified: values are as imported"],
          ["Fields with no value", quality.missing_fields.length ? quality.missing_fields.map(words).join(", ") : "None"]
        ]} />
        {Object.keys(site.source.values).length > 0 && (
          <details className="ni-details">
            <summary>Source cells as written</summary>
            <Rows rows={Object.entries(site.source.values).map(([key, value]) => [key, <Value value={value} />])} />
          </details>
        )}
        <SiteIssues siteId={site.id} counts={quality.open_issues} />
      </section>
    </>
  );
}
