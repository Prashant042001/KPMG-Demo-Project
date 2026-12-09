// Site Repository: one page of sites at a time, searched and filtered by the backend. Selecting a site opens its details.
import React, { useEffect, useState } from "react";
import { Search, X } from "lucide-react";
import { getOptions, getSites } from "./inventoryApi.js";
import SiteDetails from "./SiteDetails.jsx";
import { Badge, COORDINATE_STATUS, LoadState, Missing, Pager, Select, Value, Verified, useLoad, words } from "./ui.jsx";

const EMPTY = { region: "", technology: "", siteType: "", hasEquipment: "", verified: "", coordinateStatus: "" };

export default function SiteRepository({ siteId, onSelectSite }) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState(EMPTY);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const options = useLoad(() => getOptions(), []).data;

  // Search as the user types, after a short pause.
  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(text.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [text]);

  const { data, error, loading } = useLoad(
    () => getSites({ q, ...filters, page, pageSize }),
    [q, filters, page, pageSize]
  );

  if (siteId) return <SiteDetails siteId={siteId} onBack={() => onSelectSite(null)} />;

  const set = (key) => (value) => {
    setFilters({ ...filters, [key]: value });
    setPage(1);
  };
  const filtered = q || Object.values(filters).some(Boolean);
  const clear = () => {
    setText("");
    setFilters(EMPTY);
    setPage(1);
  };
  const rows = data?.items || [];

  return (
    <section className="card">
      <div className="ni-toolbar">
        <div className="search-box">
          <Search size={14} />
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search by Site ID or site name" aria-label="Search sites" maxLength={120} />
          {text && <button type="button" onClick={() => setText("")} aria-label="Clear search"><X size={13} /></button>}
        </div>
        <Select value={filters.region} onChange={set("region")} label="Region">
          <option value="">All regions</option>
          {(options?.regions || []).map((r) => <option key={r} value={r}>{r}</option>)}
        </Select>
        <Select value={filters.technology} onChange={set("technology")} label="Technology">
          <option value="">All technologies</option>
          {(options?.technologies || []).map((t) => <option key={t} value={t}>{t}</option>)}
        </Select>
        <Select value={filters.siteType} onChange={set("siteType")} label="Site type">
          <option value="">All site types</option>
          {(options?.site_types || []).map((t) => <option key={t} value={t}>{t}</option>)}
        </Select>
        <Select value={filters.hasEquipment} onChange={set("hasEquipment")} label="Equipment records">
          <option value="">With or without equipment</option>
          <option value="true">With equipment records</option>
          <option value="false">Without equipment records</option>
        </Select>
        <Select value={filters.coordinateStatus} onChange={set("coordinateStatus")} label="Coordinates">
          <option value="">Any coordinates</option>
          {(options?.coordinate_statuses || []).map((s) => <option key={s} value={s}>{COORDINATE_STATUS[s]?.[1] || words(s)}</option>)}
        </Select>
        <Select value={filters.verified} onChange={set("verified")} label="Verification">
          <option value="">Verified or not</option>
          <option value="true">Verified</option>
          <option value="false">Not verified</option>
        </Select>
        {filtered && <button type="button" className="link-button" onClick={clear}>Clear filters</button>}
      </div>

      <LoadState error={error} loading={loading}>
        {data && (
          <>
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead>
                  <tr>
                    <th>Site ID</th><th>Site name</th><th>Region</th><th>Locality</th><th>Site type</th><th>Structure</th>
                    <th>Technologies</th><th className="num">Latitude</th><th className="num">Longitude</th>
                    <th className="num">Equipment</th><th>Verification</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((s) => (
                    <tr key={s.id} className="is-clickable" onClick={() => onSelectSite(s.id)}>
                      <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); onSelectSite(s.id); }}>{s.site_id}</button></td>
                      <td className="strong"><Value value={s.name} /></td>
                      <td><Value value={s.region} /></td>
                      <td><Value value={s.locality} /></td>
                      <td><Value value={s.site_type} /></td>
                      <td><Value value={s.structure_type} /></td>
                      <td>{s.technologies.length ? <span className="ni-tech">{s.technologies.map((t) => <span key={t}>{t}</span>)}</span> : <Missing />}</td>
                      <td className="num">{s.latitude === null ? <Missing text="Not confirmed" /> : s.latitude.toFixed(5)}</td>
                      <td className="num">{s.longitude === null ? <Missing text="Not confirmed" /> : s.longitude.toFixed(5)}</td>
                      <td className="num">{s.asset_count ? s.asset_count : <Missing text="None recorded" />}</td>
                      <td>{s.coordinate_status === "corrected" ? <><Verified verified={s.is_verified} /> <Badge tone="warn">GPS corrected</Badge></> : <Verified verified={s.is_verified} />}</td>
                    </tr>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={11} className="empty-row">No sites match the current search and filters.</td></tr>}
                </tbody>
              </table>
            </div>
            <Pager data={data} total={data.total} noun="sites" setPage={setPage} pageSize={pageSize} setPageSize={(n) => { setPageSize(n); setPage(1); }} />
          </>
        )}
      </LoadState>
    </section>
  );
}
