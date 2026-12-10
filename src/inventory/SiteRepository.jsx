// Site Repository: one page of sites at a time, searched, filtered and sorted by the backend, as a list or on the map.
// Selecting a site opens its details.
import React, { useEffect, useState } from "react";
import { List, Map as MapIcon, Search, X } from "lucide-react";
import { getOptions, getSiteMap, getSites } from "./inventoryApi.js";
import NetworkMap from "./NetworkMap.jsx";
import SiteDetails from "./SiteDetails.jsx";
import { Badge, LoadState, Missing, Pager, Select, SortTh, Value, Verified, COORDINATE_STATUS, fmt, useLoad, words } from "./ui.jsx";

const EMPTY = {
  region: "", technology: "", siteType: "", structureType: "", powerSource: "", maintenanceZone: "",
  hasEquipment: "", verified: "", coordinateStatus: ""
};

function MapView({ query, onSelectSite }) {
  const { data, error, loading } = useLoad(() => getSiteMap(query), [JSON.stringify(query)]);
  return (
    <LoadState error={error} loading={loading}>
      {data && (
        <>
          <NetworkMap points={data.points} onSelect={onSelectSite} large />
          <p className="ni-note">
            {fmt(data.mapped)} of {fmt(data.matching)} matching sites are placed.
            {data.not_mapped > 0 && ` ${fmt(data.not_mapped)} have no usable coordinates and are not shown.`}
          </p>
        </>
      )}
    </LoadState>
  );
}

export default function SiteRepository({ siteId, onSelectSite, preset, onPresetUsed, maintenance }) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState(EMPTY);
  const [sorting, setSorting] = useState({ sort: "site_id", order: "asc" });
  const [mode, setMode] = useState("list");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const options = useLoad(() => getOptions(), []).data;

  // Filters handed over by another page (a bar of the overview, for example) replace the current ones, once.
  useEffect(() => {
    if (!preset) return;
    setFilters({ ...EMPTY, ...preset.filters });
    setText("");
    setQ("");
    setPage(1);
    onPresetUsed();
  }, [preset]);

  // Search as the user types, after a short pause.
  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(text.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [text]);

  const { data, error, loading } = useLoad(
    () => getSites({ q, ...filters, ...sorting, page, pageSize }),
    [q, filters, sorting, page, pageSize]
  );

  if (siteId) return <SiteDetails siteId={siteId} onBack={() => onSelectSite(null)} onOpenSite={onSelectSite} maintenance={maintenance} />;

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
  const sortBy = (sort, order) => {
    setSorting({ sort, order });
    setPage(1);
  };
  const rows = data?.items || [];
  const head = (label, column, className) => <SortTh label={label} column={column} className={className} {...sorting} onSort={sortBy} />;
  const choice = (key, label, all, values) => (
    <Select value={filters[key]} onChange={set(key)} label={label}>
      <option value="">{all}</option>
      {(values || []).map((v) => <option key={v} value={v}>{v}</option>)}
    </Select>
  );

  return (
    <section className="card">
      <div className="ni-toolbar">
        <div className="search-box">
          <Search size={14} />
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search by Site ID or site name" aria-label="Search sites" maxLength={120} />
          {text && <button type="button" onClick={() => setText("")} aria-label="Clear search"><X size={13} /></button>}
        </div>
        <div className="seg" role="tablist" aria-label="View">
          <button type="button" role="tab" aria-selected={mode === "list"} className={mode === "list" ? "is-active" : ""} onClick={() => setMode("list")}><List size={13} /> List</button>
          <button type="button" role="tab" aria-selected={mode === "map"} className={mode === "map" ? "is-active" : ""} onClick={() => setMode("map")}><MapIcon size={13} /> Map</button>
        </div>
      </div>
      <div className="ni-toolbar">
        {choice("region", "Region", "All regions", options?.regions)}
        {choice("technology", "Technology", "All technologies", options?.technologies)}
        {choice("siteType", "Site type", "All site types", options?.site_types)}
        {choice("structureType", "Structure type", "All structure types", options?.structure_types)}
        {choice("powerSource", "Power source", "Any power source", options?.power_sources)}
        {choice("maintenanceZone", "Maintenance zone", "All maintenance zones", options?.maintenance_zones)}
        <Select value={filters.hasEquipment} onChange={set("hasEquipment")} label="Equipment records">
          <option value="">With or without equipment</option>
          <option value="true">Equipment in the source files</option>
          <option value="false">No equipment in the source files</option>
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

      {mode === "map" ? <MapView query={{ q, ...filters }} onSelectSite={onSelectSite} /> : (
        <LoadState error={error} loading={loading}>
          {data && (
            <>
              <div className="table-scroll">
                <table className="results-table ni-table">
                  <thead>
                    <tr>
                      {head("Site ID", "site_id")}{head("Site name", "name")}{head("Region", "region")}{head("Locality", "locality")}
                      <th>Technologies</th>{head("Antennas", "antennas", "num")}{head("Site type", "site_type")}
                      <th>Power source</th><th>Maintenance zone</th>{head("Equipment", "assets", "num")}<th>Record status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((s) => (
                      <tr key={s.id} className="is-clickable" onClick={() => onSelectSite(s.id)}>
                        <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); onSelectSite(s.id); }}>{s.site_id}</button></td>
                        <td className="strong"><Value value={s.name} /></td>
                        <td><Value value={s.region} /></td>
                        <td><Value value={s.locality} /></td>
                        <td>{s.technologies.length ? <span className="ni-tech">{s.technologies.map((t) => <span key={t}>{t}</span>)}</span> : <Missing />}</td>
                        <td className="num">{s.antenna_count === null ? <Missing text="—" /> : s.antenna_count}</td>
                        <td>{s.site_type || <Missing text="Not stated" />}</td>
                        <td>{s.power_source || <Missing text="Not stated" />}</td>
                        <td>{s.maintenance_zone || <Missing text="Not stated" />}</td>
                        <td className="num">{s.equipment_records ? s.equipment_records : <Missing text="None recorded" />}</td>
                        <td>
                          <Verified verified={s.is_verified} />
                          {s.coordinate_status === "corrected" && <> <Badge tone="warn">GPS corrected</Badge></>}
                          {s.latitude === null && <> <Badge tone="bad">No position</Badge></>}
                        </td>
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
      )}
    </section>
  );
}
