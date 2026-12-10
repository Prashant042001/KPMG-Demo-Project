// List state shared by the maintenance lists, and the site and equipment picker used when a record is created.
import React, { useEffect, useState } from "react";
import { getSiteAssets, getSites } from "../inventory/inventoryApi.js";
import { useLoad } from "../inventory/ui.jsx";
import { useSearch } from "./mui.jsx";

// Filters, search text, sorting and paging of one list. A preset handed over by another page replaces the filters once.
export function useList(empty, sort, order, preset, onPresetUsed) {
  const [filters, setFilters] = useState({ ...empty, ...(preset || {}) });
  const [sorting, setSorting] = useState({ sort, order });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [version, setVersion] = useState(0);
  const search = useSearch(() => setPage(1));
  useEffect(() => {
    if (!preset) return;
    setFilters({ ...empty, ...preset });
    search.setText("");
    setPage(1);
    if (onPresetUsed) onPresetUsed();
  }, [preset]);
  const set = (key) => (value) => {
    setFilters((f) => ({ ...f, [key]: value }));
    setPage(1);
  };
  const clear = () => {
    setFilters(empty);
    search.setText("");
    setPage(1);
  };
  return {
    filters, set, clear, search, page, setPage, pageSize, sorting, version,
    setPageSize: (n) => { setPageSize(n); setPage(1); },
    sortBy: (s, o) => { setSorting({ sort: s, order: o }); setPage(1); },
    reload: () => setVersion((v) => v + 1),
    filtered: Boolean(search.q) || Object.entries(filters).some(([k, v]) => v !== (empty[k] ?? "") && v !== "" && v !== undefined),
    params: { ...filters, q: search.q, ...sorting, page, pageSize },
    deps: [filters, search.q, sorting, page, pageSize, version]
  };
}

// Chooses a site by Site ID or name, then (optionally) one of its equipment records. Demonstration equipment is marked.
export function SiteAssetPicker({ value, onChange, assetRequired = false }) {
  const search = useSearch();
  const sites = useLoad(() => (search.q ? getSites({ q: search.q, pageSize: 8 }) : Promise.resolve({ items: [] })), [search.q]).data?.items || [];
  const assets = useLoad(() => (value.site ? getSiteAssets(value.site.id, { pageSize: 100 }) : Promise.resolve({ items: [] })), [value.site?.id]).data?.items || [];
  return (
    <div className="mm-fields">
      <label className="mm-field">
        <span>Site <em>*</em></span>
        {value.site
          ? <span className="mm-meta"><b>{value.site.site_id}</b> {value.site.name || "Unnamed site"} <button type="button" className="link-button" onClick={() => onChange({ site: null, assetId: "" })}>Change</button></span>
          : <input value={search.text} onChange={(e) => search.setText(e.target.value)} placeholder="Type a Site ID or site name" maxLength={120} />}
        {!value.site && sites.length > 0 && (
          <span className="mm-pill-row">
            {sites.map((s) => <button key={s.id} type="button" className="button button-outline button-sm" onClick={() => onChange({ site: s, assetId: "" })}>{s.site_id} · {s.name || "Unnamed site"}</button>)}
          </span>
        )}
        {!value.site && search.q && sites.length === 0 && <small>No site matches.</small>}
      </label>
      <label className="mm-field">
        <span>Equipment{assetRequired && <em> *</em>}</span>
        <select value={value.assetId} disabled={!value.site} onChange={(e) => onChange({ ...value, assetId: e.target.value })}>
          <option value="">{assetRequired ? "Choose the equipment" : "Whole site (no single asset)"}</option>
          {assets.map((a) => <option key={a.id} value={a.id}>{a.equipment_type.name} · {a.asset_ref}</option>)}
        </select>
        {value.site && assets.length === 0 && <small>No equipment is recorded for this site.</small>}
      </label>
    </div>
  );
}
