// Site Details: everything stored for one site, its map position, and its equipment by infrastructure category.
import React, { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { AlertTriangle, ChevronLeft, ChevronRight, FileSpreadsheet, Layers, MapPin, RadioTower } from "lucide-react";
import { getIssues, getSite, getSiteAssets } from "./inventoryApi.js";
import AssetDetails from "./AssetDetails.jsx";
import { SiteMaintenance } from "../maintenance/MaintenancePanel.jsx";
import { Badge, COORDINATE_STATUS, Crumbs, FieldRows, LoadState, Missing, SourceRef, Value, Verified, fmt, isBlank, useLoad, words } from "./ui.jsx";

// Map tiles: only the visible map area is requested from the tile server; no site data is sent.
const TILE_URL = import.meta.env.VITE_MAP_TILE_URL || "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = import.meta.env.VITE_MAP_TILE_ATTRIBUTION || "&copy; OpenStreetMap contributors";

export function SiteMap({ latitude, longitude, label }) {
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

// Columns of the equipment table that the source may not state. One that is empty for every asset shown is left out
// of the table and named underneath instead.
const OPTIONAL = [
  ["manufacturer", "Manufacturer", (a) => a.manufacturer],
  ["model", "Model", (a) => a.model],
  ["installed", "Installed", (a) => a.installed_on || a.installation_year],
  ["status", "Status", (a) => (a.status ? words(a.status) : null)]
];

function Equipment({ site, maintenance }) {
  const [category, setCategory] = useState("");
  const [assetId, setAssetId] = useState(null);
  const { data, error, loading } = useLoad(() => getSiteAssets(site.id, { category }), [site.id, category]);
  const rows = data?.items || [];
  const choose = (code) => {
    setCategory(code);
    setAssetId(null);
  };
  const shown = OPTIONAL.filter(([, , read]) => rows.some((a) => !isBlank(read(a))));
  const unstated = OPTIONAL.filter((column) => !shown.includes(column)).map(([, label]) => label);

  return (
    <section className="card">
      <div className="card-head">
        <div><h2><Layers size={15} /> Equipment</h2><p>Records of this site only. Select a category, then an asset for its details and maintenance.</p></div>
      </div>
      {site.record_types.length > 0 && (
        <p className="ni-note">
          {fmt(site.equipment_records)} equipment records: {site.record_types.map((t) => `${t.name} ${fmt(t.records)}`).join(" · ")}.
        </p>
      )}
      <div className="filter-chips" role="tablist" aria-label="Infrastructure category">
        <button type="button" role="tab" aria-selected={category === ""} className={`chip ${category === "" ? "is-active" : ""}`} onClick={() => choose("")}>
          All <span className="chip-count">{fmt(site.equipment_records)}</span>
        </button>
        {site.record_categories.map((c) => (
          <button type="button" key={c.code} role="tab" aria-selected={category === c.code} className={`chip ${category === c.code ? "is-active" : ""}`} onClick={() => choose(c.code)}>
            {c.name} <span className="chip-count">{fmt(c.records)}</span>
          </button>
        ))}
      </div>

      <LoadState error={error} loading={loading}>
        {data && (
          <div className="table-scroll">
            <table className="results-table ni-table">
              <thead>
                <tr>
                  <th>Asset code</th><th>Equipment type</th><th>Category</th>
                  {shown.map(([key, label]) => <th key={key}>{label}</th>)}
                  <th>Specifications</th><th>Verification</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((a) => (
                  <tr key={a.id} className={`is-clickable ${a.id === assetId ? "is-selected" : ""}`} onClick={() => setAssetId(a.id)}>
                    <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); setAssetId(a.id); }}>{a.asset_code}</button></td>
                    <td className="strong">{a.equipment_type.name}</td>
                    <td>{a.category.name}</td>
                    {shown.map(([key, , read]) => <td key={key}>{isBlank(read(a)) ? <Missing text="Not stated" /> : String(read(a))}</td>)}
                    <td>{a.specifications_recorded} of {a.specifications_defined} recorded</td>
                    <td><Verified verified={a.is_verified === true} /></td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr><td colSpan={5 + shown.length} className="empty-row">
                    {category ? "No equipment of this category is recorded for this site." : "No equipment is recorded for this site."} This does not mean the site has none: the source holds no record.
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </LoadState>
      {rows.length > 0 && unstated.length > 0 && (
        <p className="ni-note ni-unstated"><b>Not stated in the source for these assets:</b> {unstated.join(", ")}, serial number, condition.</p>
      )}
      {rows.length > 0 && unstated.length === 0 && (
        <p className="ni-note ni-unstated"><b>Not stated in the source for these assets:</b> serial number, condition.</p>
      )}
      {data && data.matching > rows.length && <p className="ni-note">Showing the first {rows.length} of {fmt(data.matching)} assets.</p>}
      {assetId && <AssetDetails assetId={assetId} onClose={() => setAssetId(null)} maintenance={maintenance} />}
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

export default function SiteDetails({ siteId, onBack, onOpenSite, maintenance }) {
  const { data: site, error, loading } = useLoad(() => getSite(siteId), [siteId]);

  const crumbs = (name) => <Crumbs items={[{ label: "Network Inventory" }, { label: "Site Repository", onClick: onBack }, { label: name }]} />;
  if (!site) {
    return <>{crumbs("Site")}<LoadState loading={loading} error={error} /></>;
  }
  const { previous, next, index, of } = site.position;
  const step = (target, label, icon, after) => (
    <button type="button" className="button button-outline button-sm" disabled={!target || !onOpenSite}
      title={target ? `${target.name || "Unnamed site"} · Site ID ${target.site_id}` : undefined} onClick={() => onOpenSite(target.id)}>
      {!after && icon}{label}{after && icon}
    </button>
  );

  const gps = site.coordinates;
  const [tone, statusLabel] = COORDINATE_STATUS[gps.status] || ["neutral", "No coordinates"];
  const quality = site.data_quality;
  const extra = [...Object.entries(site.attributes), ...Object.entries(site.external_ids)];

  return (
    <>
      <div className="ni-nav">
        {crumbs(site.name || `Site ID ${site.site_id}`)}
        <span className="ni-nav-steps">
          {step(previous, "Previous site", <ChevronLeft size={13} />, false)}
          Site {fmt(index)} of {fmt(of)}
          {step(next, "Next site", <ChevronRight size={13} />, true)}
        </span>
      </div>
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
          <FieldRows rows={[
            ["Site ID", site.site_id],
            ["Site name", site.name],
            ["Operator", site.operator.name],
            ["Region / district", site.region],
            ["Locality", site.locality],
            ["Address", site.address],
            ["Site type", site.site_type],
            ["Structure type", site.structure_type],
            ["Operational status", site.status && words(site.status)],
            ["Technologies", site.technologies, <span className="ni-tech">{site.technologies.map((t) => <span key={t}>{t}</span>)}</span>],
            ["Antennas reported", site.antenna_count, <>{site.antenna_count} <span className="ni-missing">(site figure as reported; no antenna records)</span></>],
            ...extra.map(([key, value]) => [words(key), value])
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

      <Equipment site={site} maintenance={maintenance} />

      <section className="card">
        <SiteMaintenance siteId={site.id} nav={maintenance} />
        {maintenance && (
          <div className="mm-actions">
            <button type="button" className="button button-primary button-sm" onClick={() => maintenance.go("m360", { siteId: String(site.id) })}>Site Maintenance 360</button>
            <button type="button" className="button button-outline button-sm" onClick={() => maintenance.go("mreports", { siteId: String(site.id), _action: "pdf" })}>Generate site maintenance PDF</button>
            <button type="button" className="button button-outline button-sm" onClick={() => maintenance.go("mreports", { siteId: String(site.id), _action: "last" })}>Last Maintenance Report</button>
          </div>
        )}
      </section>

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
