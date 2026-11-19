import React, { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  AlertTriangle, ChevronDown, Crosshair, Database, Info, Loader2, Map as MapIcon, MapPin, Radar,
  Search, TrendingDown, Upload, X, Zap
} from "lucide-react";
import { createGis, getGis, getGisSite } from "./api.js";
import PaymentChart from "./PaymentChart.jsx";
import {
  ABOVE_BENCHMARK, DEFAULT_RADIUS_KM, RADII_KM, benchmark, money, moneyShort, pct
} from "./proximity.js";

// Map tiles: only the visible map area is requested from the tile server; no site or payment data is sent.
// Point VITE_MAP_TILE_URL at a company-approved tile server if public OpenStreetMap tiles are not allowed.
const TILE_URL = import.meta.env.VITE_MAP_TILE_URL || "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = import.meta.env.VITE_MAP_TILE_ATTRIBUTION || "&copy; OpenStreetMap contributors";

const COLORS = { paid: "#00338d", unpaid: "#9aa6b4", selected: "#f28c28", above: "#c8423c", ring: "#1d5bd8" };

// Wording that depends on where the payment rows come from.
const WORDS = {
  derived: { rows: "master rows", data: "master data", from: "the master database", tnumber: "not derived in the master data" },
  direct: { rows: "payment rows", data: "payment file", from: "the payment file", tnumber: "not in the payment file" }
};

/* ------------------------------------------------------------------ map */

function markerStyle(s, focus, hoverId) {
  const base = s.payment_count ? COLORS.paid : COLORS.unpaid;
  const hovered = s.site_id === hoverId;
  if (!focus) {
    return { radius: hovered ? 10 : 7, weight: 2, color: hovered ? COLORS.selected : "#fff", fillColor: base, fillOpacity: 0.9, opacity: 1 };
  }
  if (s.site_id === focus.selectedId) {
    return { radius: 11, weight: 3, color: "#fff", fillColor: COLORS.selected, fillOpacity: 1, opacity: 1 };
  }
  if (focus.members.has(s.site_id)) {
    return {
      radius: hovered ? 11 : 9, weight: hovered ? 3 : 2, color: hovered ? COLORS.selected : "#fff",
      fillColor: focus.above.has(s.site_id) ? COLORS.above : base, fillOpacity: 1, opacity: 1
    };
  }
  return { radius: 5, weight: 1, color: "#fff", fillColor: base, fillOpacity: 0.25, opacity: 0.4 };
}

function SiteMap({ sites, focus, hoverId, onSelect, onTileError }) {
  const el = useRef(null);
  const map = useRef(null);
  const layer = useRef(null);
  const ring = useRef(null);
  const markers = useRef({});

  useEffect(() => {
    map.current = L.map(el.current, { zoomControl: true, preferCanvas: true }).setView([-28.5, 24.5], 5);
    const tiles = L.tileLayer(TILE_URL, { maxZoom: 18, attribution: TILE_ATTRIBUTION }).addTo(map.current);
    let reported = false;
    tiles.on("tileerror", () => {
      if (!reported) onTileError();
      reported = true;
    });
    layer.current = L.layerGroup().addTo(map.current);
    return () => map.current.remove();
  }, []);

  useEffect(() => {
    layer.current.clearLayers();
    markers.current = {};
    const plotted = sites.filter((s) => s.has_coordinates);
    plotted.forEach((s) => {
      markers.current[s.site_id] = L.circleMarker([s.lat, s.lon], markerStyle(s, null, null))
        .bindTooltip(`<b>${s.site_id}</b>${s.site_name ? ` · ${s.site_name}` : ""}<br>${moneyShort(s.payment_total ?? 0)} · ${s.payment_count} payment row(s)`)
        .on("click", () => onSelect(s.site_id))
        .addTo(layer.current);
    });
    if (plotted.length) {
      map.current.fitBounds(L.latLngBounds(plotted.map((s) => [s.lat, s.lon])).pad(0.2), { maxZoom: 12 });
    }
  }, [sites]);

  // Restyle markers when the selection, radius or hovered row changes.
  useEffect(() => {
    sites.forEach((s) => {
      const m = markers.current[s.site_id];
      if (!m) return;
      m.setStyle(markerStyle(s, focus, hoverId));
      if (focus && (focus.members.has(s.site_id) || s.site_id === hoverId)) m.bringToFront();
    });
    markers.current[focus?.selectedId]?.bringToFront();
  }, [sites, focus, hoverId]);

  // Draw the benchmark radius and zoom to it.
  useEffect(() => {
    ring.current?.remove();
    ring.current = null;
    if (!focus?.center) return;
    ring.current = L.circle([focus.center.lat, focus.center.lon], {
      radius: focus.radiusKm * 1000, color: COLORS.ring, weight: 1.5, dashArray: "6 6",
      fillColor: COLORS.ring, fillOpacity: 0.06, interactive: false
    }).addTo(map.current);
    map.current.fitBounds(ring.current.getBounds(), { padding: [24, 24] });
  }, [focus?.center?.site_id, focus?.radiusKm]);

  return <div ref={el} className="gis-map" role="region" aria-label="Site map" />;
}

/* ------------------------------------------------------------ inspector */

function SiteList({ sites, stats, radiusKm, onSelect }) {
  const [filter, setFilter] = useState("");
  const list = useMemo(() => {
    const term = filter.trim().toLowerCase();
    return sites.filter((s) =>
      !term || [s.site_id, s.site_name, s.region, s.property_owner, s.tnumber].some((v) => (v || "").toLowerCase().includes(term))
    );
  }, [sites, filter]);

  return (
    <>
      <div className="insp-head">
        <div>
          <h4>Sites</h4>
          <small>{stats.sites_in_site_list} in site list · {stats.sites_with_coordinates} mapped</small>
        </div>
      </div>
      <div className="insp-hint">
        <Radar size={16} />
        <span>Select a site to compare its rental and electricity cost with every site within <b>{radiusKm} km</b>.</span>
      </div>
      <div className="search-box">
        <Search size={15} />
        <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)}
          placeholder="Site ID, name, region, owner, T-number" aria-label="Find site" />
      </div>
      <ul className="site-list">
        {list.map((s) => (
          <li key={s.site_id}>
            <button type="button" onClick={() => onSelect(s.site_id)}>
              <span className={`dot ${s.payment_count ? "paid" : ""}`} />
              <span className="site-main">
                <b>{s.site_id}{s.site_name && <span> · {s.site_name}</span>}</b>
                <small>{[s.region, s.property_owner].filter(Boolean).join(" · ") || "—"}</small>
              </span>
              <span className="site-meta">
                <b>{s.payment_count ? moneyShort(s.payment_total) : "No payments"}</b>
                {!s.has_coordinates ? <em>Not mapped</em> : <small>{s.payment_count} pmt{s.payment_count === 1 ? "" : "s"}</small>}
              </span>
            </button>
          </li>
        ))}
        {list.length === 0 && <li className="gis-muted">No sites match.</li>}
      </ul>
    </>
  );
}

function CompareBar({ label, value, med }) {
  const max = Math.max(value ?? 0, med ?? 0, 1);
  const v = med > 0 && value != null ? value / med - 1 : null;
  return (
    <div className="cmp-row">
      <div className="cmp-label">
        <span>{label}</span>
        <span className={`var-pill ${v > ABOVE_BENCHMARK ? "is-high" : v != null && v < 0 ? "is-low" : ""}`}>{pct(v)}</span>
      </div>
      <div className="cmp-track" title={`Site ${money(value)} · median ${money(med)}`}>
        <div className="cmp-fill" style={{ width: `${((value ?? 0) / max) * 100}%` }} />
        {med != null && <div className="cmp-median" style={{ left: `${(med / max) * 100}%` }} />}
      </div>
      <div className="cmp-values"><b>{money(value)}</b><span>median {money(med)}</span></div>
    </div>
  );
}

function Benchmark({ bench, radiusKm, onRadius, onSelect, onHover }) {
  if (!bench) {
    return <p className="gis-muted"><Info size={14} /> This site has no coordinates, so it cannot be compared with nearby sites.</p>;
  }
  const { center, median: med, savings } = bench;
  return (
    <div className="bench">
      <div className="bench-summary">
        <div>
          <span className="bench-k">Sites within {radiusKm} km</span>
          <strong>{bench.neighbours}</strong>
          <small>{bench.paidCount} with payments</small>
        </div>
        <div>
          <span className="bench-k">Above median +{ABOVE_BENCHMARK * 100}%</span>
          <strong className={bench.aboveCount ? "is-high" : ""}>{bench.aboveCount}</strong>
          <small>sites flagged</small>
        </div>
      </div>

      {bench.neighbours === 0 ? (
        <div className="insp-hint">
          <Info size={16} />
          <span>
            No other sites within {radiusKm} km.
            {radiusKm < RADII_KM[RADII_KM.length - 1] && (
              <> <button type="button" className="link-button inline" onClick={() => onRadius(RADII_KM[RADII_KM.length - 1])}>Widen to {RADII_KM[RADII_KM.length - 1]} km</button></>
            )}
          </span>
        </div>
      ) : (
        <>
          <div className="opportunity">
            <TrendingDown size={18} />
            <div>
              <span>Savings opportunity in this cluster</span>
              <strong>{money(savings.total)}</strong>
              <small>
                If sites above the cluster median were brought to it · Rental {moneyShort(savings.rental)} · Electricity {moneyShort(savings.electricity)}
              </small>
            </div>
          </div>

          <h5>This site vs cluster median</h5>
          {center.payment_count ? (
            <div className="cmp">
              <CompareBar label="Rental + Fixed" value={center.rental_total} med={med.rental_total} />
              <CompareBar label="Variable Electricity" value={center.electricity_total} med={med.electricity_total} />
              <CompareBar label="Total" value={center.payment_total} med={med.payment_total} />
            </div>
          ) : (
            <p className="gis-muted">No payments are linked to this site.</p>
          )}

          <h5>Sites in radius</h5>
          <div className="table-scroll bench-table">
            <table className="results-table">
              <thead>
                <tr><th>Site</th><th className="num">km</th><th className="num">Rental</th><th className="num">Electricity</th><th className="num">vs median</th></tr>
              </thead>
              <tbody>
                {bench.rows.map((s) => (
                  <tr key={s.site_id}
                    className={`${s.site_id === center.site_id ? "is-current" : ""} ${s.above ? "is-above" : ""}`}
                    onClick={() => s.site_id !== center.site_id && onSelect(s.site_id)}
                    onMouseEnter={() => onHover(s.site_id)} onMouseLeave={() => onHover(null)}
                    title={s.site_name || s.site_id}>
                    <td><b>{s.site_id}</b></td>
                    <td className="num">{s.distance.toFixed(1)}</td>
                    <td className="num">{moneyShort(s.rental_total)}</td>
                    <td className="num">{moneyShort(s.electricity_total)}</td>
                    <td className="num"><span className={`var-pill ${s.above ? "is-high" : s.variance != null && s.variance < 0 ? "is-low" : ""}`}>{pct(s.variance)}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="bench-note">
            Totals cover all linked payment rows. Medians use the {bench.paidCount} site(s) with payments. Click a row to make it the reference site.
          </p>
        </>
      )}
    </div>
  );
}

function Details({ site, words }) {
  return (
    <table className="kv-table">
      <tbody>
        {site.site_name && <tr><th>Site name</th><td>{site.site_name}</td></tr>}
        <tr><th>Property owner</th><td>{site.property_owner || "—"}</td></tr>
        <tr><th>Region</th><td>{site.region || "—"}</td></tr>
        {site.site_status && <tr><th>Status</th><td>{site.site_status}</td></tr>}
        <tr><th>T-number</th><td>{site.tnumber || words.tnumber}</td></tr>
        <tr><th>Coordinates</th><td>{site.has_coordinates ? `${site.lat}, ${site.lon}` : "not available"}</td></tr>
        <tr><th>Rental + Fixed</th><td>{money(site.rental_total)}</td></tr>
        <tr><th>Variable Electricity</th><td>{money(site.electricity_total)}</td></tr>
        <tr><th>Payment rows</th><td>{site.payment_count}{site.payment_total != null ? ` · total ${money(site.payment_total)}` : ""}</td></tr>
      </tbody>
    </table>
  );
}

function Payments({ detail, words }) {
  if (!detail) return <p className="gis-muted"><Loader2 size={14} className="spin" /> Loading payments…</p>;
  const { payments, fields } = detail;
  const label = (key, fallback) => fields?.[key] || fallback;
  if (!payments.length) return <p className="gis-muted">No rows in {words.from} are linked to this Site ID.</p>;
  return (
    <>
      <div className="table-scroll gis-payments">
        <table className="results-table">
          <thead>
            <tr>
              <th>{label("vendor_name", "Vendor")}</th>
              <th>{label("payment_date", "Date")}</th>
              <th>Type</th>
              <th className="num">{label("payment_amount", "Amount")}</th>
            </tr>
          </thead>
          <tbody>
            {payments.map((p) => (
              <tr key={p.row} title={`Source row ${p.row}${p.vendor_site_code ? ` · ${p.vendor_site_code}` : ""}${p.tnumber ? ` · ${p.tnumber}` : ""}`}>
                <td>{p.vendor_name}</td>
                <td>{p.payment_date}</td>
                <td><span className={`type-pill ${p.payment_type?.startsWith("Rental") ? "is-rental" : ""}`}>{p.payment_type?.startsWith("Rental") ? "Rental" : "Electricity"}</span></td>
                <td className="num">{p.payment_amount}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {detail.payments_truncated && <p className="gis-muted">Showing the first {payments.length} rows.</p>}
    </>
  );
}

function Inspector({ site, detail, bench, words, radiusKm, onRadius, onSelect, onHover, onClose }) {
  const [tab, setTab] = useState("benchmark");
  const active = tab === "benchmark" && !site.has_coordinates ? "details" : tab;
  const tabs = [
    ["benchmark", "Nearby benchmark", site.has_coordinates],
    ["details", "Details", true],
    ["payments", `Payments (${site.payment_count})`, true]
  ];
  return (
    <>
      <div className="insp-head">
        <div>
          <span className="insp-eyebrow"><MapPin size={13} /> Site</span>
          <h4>{site.site_id}{site.site_name && <span> · {site.site_name}</span>}</h4>
          <small>{[site.region, site.property_owner].filter(Boolean).join(" · ") || "No region or owner"}</small>
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close site" title="Back to all sites"><X size={16} /></button>
      </div>
      {!site.in_site_list && (
        <div className="notice"><AlertTriangle size={15} /><span>Paid in the {words.data} but not in the Operational Site List Summary.</span></div>
      )}
      <div className="insp-tabs" role="tablist">
        {tabs.filter(([, , on]) => on).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={active === key}
            className={active === key ? "is-active" : ""} onClick={() => setTab(key)}>{label}</button>
        ))}
      </div>
      {active === "benchmark" && <Benchmark bench={bench} radiusKm={radiusKm} onRadius={onRadius} onSelect={onSelect} onHover={onHover} />}
      {active === "details" && <Details site={site} words={words} />}
      {active === "payments" && <Payments detail={detail} words={words} />}
    </>
  );
}

/* --------------------------------------------------------- page chrome */

function SourceSwitch({ mode, ready, onChange }) {
  return (
    <div className="seg" role="tablist" aria-label="GIS data source">
      <button type="button" role="tab" aria-selected={mode === "derived"} className={mode === "derived" ? "is-active" : ""}
        onClick={() => onChange("derived")} title={ready ? "Uses the latest derivation run" : "Run the derivation first"}>
        <Database size={14} /> Master database
      </button>
      <button type="button" role="tab" aria-selected={mode === "direct"} className={mode === "direct" ? "is-active" : ""}
        onClick={() => onChange("direct")} title="Upload a site list and, optionally, payments">
        <Upload size={14} /> Direct upload
      </button>
    </div>
  );
}

function Kpis({ data }) {
  const { stats, sites } = data;
  const sum = (k) => sites.reduce((a, s) => a + (s[k] || 0), 0);
  const items = [
    ["Sites mapped", stats.sites_with_coordinates.toLocaleString(), `of ${stats.sites_in_site_list.toLocaleString()} in the site list`],
    ["Sites with payments", stats.sites_with_payments.toLocaleString(), `${stats.master_rows_linked_to_listed_sites.toLocaleString()} linked rows`],
    ["Rental + Fixed", moneyShort(sum("rental_total")), "linked to listed sites"],
    ["Variable Electricity", moneyShort(sum("electricity_total")), "linked to listed sites"]
  ];
  return (
    <div className="gis-kpis">
      {items.map(([k, v, s]) => (
        <div key={k}><span>{k}</span><strong>{v}</strong><small>{s}</small></div>
      ))}
    </div>
  );
}

function DataNotes({ data, words, onSelect }) {
  const [open, setOpen] = useState(false);
  const unlisted = data.stats.paid_site_ids_not_in_site_list;
  const count = data.notes.length + (unlisted > 0 ? 1 : 0);
  if (!count) return null;
  return (
    <div className="notes">
      <button type="button" className={`notes-toggle ${open ? "is-open" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open}>
        <AlertTriangle size={14} /> Data notes <span className="notes-count">{count}</span> <ChevronDown size={14} />
      </button>
      {open && (
        <div className="notes-pop">
          <ul>
            {data.notes.map((n) => <li key={n}>{n}</li>)}
            {unlisted > 0 && (
              <li>
                {unlisted} Site ID(s) paid in the {words.data} are not in the Operational Site List, so they cannot be mapped:
                <span className="unlisted-ids">
                  {data.stats.unlisted_site_ids.map((id) => (
                    <button type="button" key={id} className="link-button" onClick={() => { onSelect(id); setOpen(false); }}>{id}</button>
                  ))}
                </span>
              </li>
            )}
          </ul>
        </div>
      )}
    </div>
  );
}

// Builds the map without T-number derivation: site list file(s) plus an optional payment file.
function DirectUpload({ busy, error, onLoad }) {
  const [sites, setSites] = useState([]);
  const [payments, setPayments] = useState([]);
  return (
    <section className="panel gis-upload">
      <div>
        <h4><Upload size={16} /> Map from uploaded files</h4>
        <p className="gis-muted">
          No T-number derivation needed. Payment rows are linked by their own Site ID column, or where the Vendor Site
          Code equals the site's Account Number.
        </p>
      </div>
      <div className="gis-upload-grid">
        <label className={`gis-file ${sites.length ? "has-file" : ""}`}>
          <b>Operational Site List Summary <span className="req">Required</span></b>
          <input type="file" accept=".xlsx,.xls,.csv" multiple onChange={(e) => setSites([...e.target.files])} />
          <small>{sites.length ? sites.map((f) => f.name).join(", ") : "Account Number, Site ID and latitude / longitude columns"}</small>
          <em><Upload size={13} /> {sites.length ? "Change" : "Choose file(s)"}</em>
        </label>
        <label className={`gis-file ${payments.length ? "has-file" : ""}`}>
          <b>Payment file <span className="opt">Optional</span></b>
          <input type="file" accept=".xlsx,.xls,.csv" onChange={(e) => setPayments([...e.target.files])} />
          <small>{payments.length ? payments[0].name : "Site ID or Vendor Site Code, plus vendor, date, invoice and amount columns"}</small>
          <em><Upload size={13} /> {payments.length ? "Change" : "Choose file"}</em>
        </label>
      </div>
      {error && (
        <div className="notice is-error">
          <AlertTriangle size={15} />
          <span>{error.message}{error.details?.length > 0 && <ul className="message-list">{error.details.map((d) => <li key={d}>{d}</li>)}</ul>}</span>
        </div>
      )}
      <button type="button" className="button button-primary gis-cta" disabled={!sites.length || busy}
        onClick={() => onLoad({ sites, payments })}>
        {busy ? <Loader2 size={15} className="spin" /> : <MapIcon size={15} />} Show sites on map
      </button>
    </section>
  );
}

export default function GisView({ job, onGoToDerivation }) {
  const ready = job?.status === "completed";
  const [mode, setMode] = useState(ready ? "derived" : "direct"); // "derived" | "direct"
  const [directJobId, setDirectJobId] = useState(null);
  const [directBusy, setDirectBusy] = useState(false);
  const [directError, setDirectError] = useState(null);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [tileError, setTileError] = useState(false);
  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [radiusKm, setRadiusKm] = useState(DEFAULT_RADIUS_KM);
  const [hoverId, setHoverId] = useState(null);

  const jobId = mode === "derived" ? (ready ? job.job_id : null) : directJobId;
  const words = WORDS[mode];

  useEffect(() => {
    setData(null);
    setError("");
    setSelected(null);
    setDetail(null);
    if (!jobId) return;
    let live = true;
    getGis(jobId).then((d) => live && setData(d)).catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [jobId]);

  useEffect(() => {
    setDetail(null);
    setHoverId(null);
    if (!selected || !jobId) return;
    let live = true;
    getGisSite(jobId, selected)
      .then((d) => live && setDetail(d))
      .catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [selected, jobId]);

  const loadDirect = async (files) => {
    setDirectBusy(true);
    setDirectError(null);
    try {
      const res = await createGis(files);
      setDirectJobId(res.job_id);
    } catch (e) {
      setDirectError(e instanceof TypeError
        ? { message: "The processing backend is not reachable. Start the FastAPI server and try again." }
        : { message: e.message, details: e.details });
    } finally {
      setDirectBusy(false);
    }
  };

  const sites = data?.sites || [];
  const site = sites.find((s) => s.site_id === selected) || detail?.site || null;
  const bench = useMemo(() => (site ? benchmark(site, sites, radiusKm) : null), [site?.site_id, sites, radiusKm]);
  const focus = useMemo(() => (bench ? {
    selectedId: site.site_id,
    center: bench.center,
    radiusKm,
    members: new Set(bench.rows.map((r) => r.site_id)),
    above: new Set(bench.rows.filter((r) => r.above).map((r) => r.site_id))
  } : null), [bench]);

  const toolbar = (
    <div className="gis-toolbar">
      <SourceSwitch mode={mode} ready={ready} onChange={setMode} />
      {mode === "direct" && directJobId && (
        <span className="gis-source">
          {data?.payment_file ? <>Payments from <b>{data.payment_file}</b></> : "Site details only"}
          <button type="button" className="link-button" onClick={() => setDirectJobId(null)}>Change files</button>
        </span>
      )}
      {mode === "derived" && ready && <span className="gis-source">Linked by derived Site ID from the latest run</span>}
      <span className="grow" />
      {data && <DataNotes data={data} words={words} onSelect={setSelected} />}
    </div>
  );

  if (mode === "direct" && !directJobId) {
    return <>{toolbar}<DirectUpload busy={directBusy} error={directError} onLoad={loadDirect} /></>;
  }

  if (mode === "derived" && !ready) {
    return (
      <>
        {toolbar}
        <section className="panel gis-empty">
          <Database size={26} />
          <h3>Generate the master database first</h3>
          <p>
            The map links each site in the Operational Site List Summary to its payments in the master database. Run the
            T-number &amp; Site ID derivation with an Operational Site List Summary that has latitude and longitude
            columns, or map uploaded files directly.
          </p>
          {job && (job.status === "queued" || job.status === "running") && (
            <p className="gis-muted"><Loader2 size={14} className="spin" /> A run is in progress ({job.progress}%).</p>
          )}
          <div className="gis-empty-actions">
            <button type="button" className="button button-primary gis-cta" onClick={onGoToDerivation}>
              <Zap size={15} /> Go to T-number derivation
            </button>
            <button type="button" className="button button-outline gis-cta" onClick={() => setMode("direct")}>
              <Upload size={15} /> Map uploaded files
            </button>
          </div>
        </section>
      </>
    );
  }

  return (
    <>
      {toolbar}
      {data && <Kpis data={data} />}
      <section className="gis-layout">
        <div className="panel gis-map-panel">
          <SiteMap sites={sites} focus={focus} hoverId={hoverId} onSelect={setSelected} onTileError={() => setTileError(true)} />

          <div className="map-overlay map-radius" role="group" aria-label="Benchmark radius">
            <span><Crosshair size={13} /> Radius</span>
            {RADII_KM.map((r) => (
              <button key={r} type="button" className={r === radiusKm ? "is-active" : ""} aria-pressed={r === radiusKm}
                onClick={() => setRadiusKm(r)}>{r} km</button>
            ))}
          </div>

          <div className="map-overlay map-legend">
            {focus ? (
              <>
                <span><i className="dot selected" /> Selected</span>
                <span><i className="dot paid" /> Within {radiusKm} km</span>
                <span><i className="dot above" /> &gt; median +{ABOVE_BENCHMARK * 100}%</span>
                <span><i className="dot faded" /> Outside radius</span>
              </>
            ) : (
              <>
                <span><i className="dot paid" /> Payments linked</span>
                <span><i className="dot" /> No payments</span>
              </>
            )}
          </div>

          {tileError && (
            <div className="map-overlay map-tile-note" title="Set VITE_MAP_TILE_URL to an approved tile server">
              <AlertTriangle size={13} /> Map background unavailable; sites are still plotted
            </div>
          )}
        </div>

        <aside className="panel gis-side">
          {error && <div className="notice is-error"><span>{error}</span></div>}
          {!data && !error && <p className="gis-muted"><Loader2 size={14} className="spin" /> Loading sites…</p>}
          {data && site && (
            <Inspector key={site.site_id} site={site} detail={detail} bench={bench} words={words} radiusKm={radiusKm}
              onRadius={setRadiusKm} onSelect={setSelected} onHover={setHoverId} onClose={() => setSelected(null)} />
          )}
          {data && !site && <SiteList sites={sites} stats={data.stats} radiusKm={radiusKm} onSelect={setSelected} />}
        </aside>
      </section>

      {data && (
        <PaymentChart chart={detail ? detail.chart : data.chart} scope={detail ? detail.site.site_id : null} onClear={() => setSelected(null)} />
      )}
    </>
  );
}
