// Equipment Register: the equipment records of every site in one list, searched, filtered and sorted by the backend.
// Source inventory records and demonstration assets, each marked with what it is; the totals count source records
// only. Selecting an asset opens its details and maintenance; from there its site can be opened.
import React, { useEffect, useState } from "react";
import { Search, X } from "lucide-react";
import { getAssets, getOptions } from "./inventoryApi.js";
import AssetDetails from "./AssetDetails.jsx";
import { Badge, LoadState, Missing, Pager, Select, SortTh, Verified, fmt, isBlank, useLoad, words } from "./ui.jsx";

const EMPTY = { category: "", equipmentType: "", manufacturer: "", region: "", status: "", hasManufacturer: "", hasSpecifications: "", recordType: "" };

export default function EquipmentRegister({ preset, onPresetUsed, onOpenSite, maintenance }) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState(EMPTY);
  const [sorting, setSorting] = useState({ sort: "site_id", order: "asc" });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [assetId, setAssetId] = useState(null);
  const options = useLoad(() => getOptions(), []).data;

  // Filters handed over by another page replace the current ones, once.
  useEffect(() => {
    if (!preset) return;
    // Another page can hand over filters, or one asset to open (a maintenance record links to its equipment).
    const { assetId: open = null, ...handed } = preset.filters || {};
    setFilters({ ...EMPTY, ...handed });
    setText("");
    setQ("");
    setPage(1);
    setAssetId(open);
    onPresetUsed();
  }, [preset]);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(text.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [text]);

  const { data, error, loading } = useLoad(
    () => getAssets({ q, ...filters, ...sorting, page, pageSize }),
    [q, filters, sorting, page, pageSize]
  );

  const set = (key) => (value) => {
    // An equipment type belongs to one category: changing the category clears a type that is not in it.
    const next = { ...filters, [key]: value };
    if (key === "category" && value && !(options?.equipment_types || []).some((t) => t.code === filters.equipmentType && t.category === value)) next.equipmentType = "";
    setFilters(next);
    setPage(1);
    setAssetId(null);
  };
  const filtered = q || Object.values(filters).some(Boolean);
  const clear = () => {
    setText("");
    setFilters(EMPTY);
    setPage(1);
    setAssetId(null);
  };
  const sortBy = (sort, order) => {
    setSorting({ sort, order });
    setPage(1);
  };
  const rows = data?.items || [];
  const types = (options?.equipment_types || []).filter((t) => !filters.category || t.category === filters.category);
  const head = (label, column, className) => <SortTh label={label} column={column} className={className} {...sorting} onSort={sortBy} />;
  // Status is stated for very few assets: the column appears only when a row on the page carries one.
  const withStatus = rows.some((a) => !isBlank(a.status));

  return (
    <>
      <section className="card">
        <div className="ni-toolbar">
          <div className="search-box">
            <Search size={14} />
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search by Site ID, site name, manufacturer or asset code" aria-label="Search equipment" maxLength={120} />
            {text && <button type="button" onClick={() => setText("")} aria-label="Clear search"><X size={13} /></button>}
          </div>
        </div>
        <div className="ni-toolbar">
          <Select value={filters.category} onChange={set("category")} label="Infrastructure category">
            <option value="">All categories</option>
            {(options?.categories || []).map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
          </Select>
          <Select value={filters.equipmentType} onChange={set("equipmentType")} label="Equipment type">
            <option value="">All equipment types</option>
            {types.map((t) => <option key={t.code} value={t.code}>{t.name}</option>)}
          </Select>
          <Select value={filters.manufacturer} onChange={set("manufacturer")} label="Manufacturer">
            <option value="">All manufacturers</option>
            {(options?.manufacturers || []).map((m) => <option key={m} value={m}>{m}</option>)}
          </Select>
          <Select value={filters.region} onChange={set("region")} label="Region">
            <option value="">All regions</option>
            {(options?.regions || []).map((r) => <option key={r} value={r}>{r}</option>)}
          </Select>
          <Select value={filters.hasManufacturer} onChange={set("hasManufacturer")} label="Manufacturer recorded">
            <option value="">With or without a manufacturer</option>
            <option value="true">Manufacturer recorded</option>
            <option value="false">No manufacturer in the source</option>
          </Select>
          <Select value={filters.hasSpecifications} onChange={set("hasSpecifications")} label="Specifications recorded">
            <option value="">With or without specifications</option>
            <option value="true">Specifications recorded</option>
            <option value="false">No specifications in the source</option>
          </Select>
          <Select value={filters.status} onChange={set("status")} label="Reported status">
            <option value="">Any reported status</option>
            <option value="faulty">Reported faulty</option>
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
                      {head("Site ID", "site_id")}{head("Site name", "site_name")}{head("Region", "region")}
                      {head("Equipment type", "equipment_type")}<th>Category</th><th>Asset code</th>{head("Manufacturer", "manufacturer")}
                      <th>Installed</th>{withStatus && <th>Status</th>}{head("Specifications", "specifications")}<th>Verification</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((a) => (
                      <tr key={a.id} className={`is-clickable ${a.id === assetId ? "is-selected" : ""}`} onClick={() => setAssetId(a.id)}>
                        <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); onOpenSite(a.site.id); }}>{a.site.site_id}</button></td>
                        <td>{a.site.name || <Missing text="Unnamed site" />}</td>
                        <td>{a.site.region || <Missing text="Not stated" />}</td>
                        <td className="strong">{a.equipment_type.name}</td>
                        <td>{a.category.name}</td>
                        <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); setAssetId(a.id); }}>{a.asset_code}</button></td>
                        <td>{a.manufacturer || <Missing text="Not stated" />}</td>
                        <td>{a.installed_on || a.installation_year || <Missing text="Not stated" />}</td>
                        {withStatus && <td>{a.status ? words(a.status) : <Missing text="Not stated" />}</td>}
                        <td>{a.specifications_recorded} of {a.specifications_defined} recorded</td>
                        <td><Verified verified={a.is_verified === true} /></td>
                      </tr>
                    ))}
                    {rows.length === 0 && <tr><td colSpan={withStatus ? 11 : 10} className="empty-row">No equipment matches the current search and filters.</td></tr>}
                  </tbody>
                </table>
              </div>
              <Pager data={data} noun="records" setPage={setPage} pageSize={pageSize} setPageSize={(n) => { setPageSize(n); setPage(1); }} />
              <p className="ni-note">
                The register holds {fmt(data.total + data.demonstration_total)} equipment records. A record is not a verified physical asset until it is verified on site; the source of each record is shown in its details.
              </p>
              <p className="ni-note">
                Model, serial number and condition are not stated in the source; a value shown as not stated was not supplied and is not filled in.
              </p>
            </>
          )}
        </LoadState>
      </section>
      {assetId && <AssetDetails assetId={assetId} onClose={() => setAssetId(null)} onOpenSite={onOpenSite} maintenance={maintenance} />}
    </>
  );
}
