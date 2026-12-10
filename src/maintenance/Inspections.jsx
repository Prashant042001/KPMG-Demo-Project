// Inspections: every inspection run with its result counts. An inspection opens in its work order.
import React from "react";
import { getInspections, getOptions } from "./maintenanceApi.js";
import { Badge, LoadState, Pager, Select, SortTh, fmt, useLoad } from "../inventory/ui.jsx";
import { AssetCell, CommonFilters, Composition, Prov, SearchBox, SiteCell, State, moment, stateLabel } from "./mui.jsx";
import { useList } from "./lists.jsx";

const EMPTY = { region: "", equipmentType: "", recordType: "", state: "", technicianId: "", hasFailures: "", siteId: "", assetId: "" };

export default function Inspections({ nav, preset, onPresetUsed }) {
  const list = useList(EMPTY, "completed_at", "desc", preset, onPresetUsed);
  const options = useLoad(() => getOptions(), []).data;
  const { data, error, loading } = useLoad(() => getInspections(list.params), list.deps);
  const head = (label, column) => <SortTh label={label} column={column} {...list.sorting} onSort={list.sortBy} />;
  const rows = data?.items || [];
  return (
    <section className="card">
      <div className="ni-toolbar"><SearchBox search={list.search} placeholder="Search by inspection, Site ID, site name or equipment" /></div>
      <div className="ni-toolbar">
        <Select value={list.filters.state} onChange={list.set("state")} label="Status">
          <option value="">Any status</option>
          {(options?.states.inspection || []).map((s) => <option key={s} value={s}>{stateLabel(s)}</option>)}
        </Select>
        <Select value={list.filters.hasFailures} onChange={list.set("hasFailures")} label="Failed checks">
          <option value="">With or without failed checks</option><option value="true">With a failed check</option><option value="false">No failed check</option>
        </Select>
        <Select value={list.filters.technicianId} onChange={list.set("technicianId")} label="Technician">
          <option value="">Any technician</option>
          {(options?.technicians || []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </Select>
        <CommonFilters options={options} filters={list.filters} set={list.set} />
        {list.filtered && <button type="button" className="link-button" onClick={list.clear}>Clear filters</button>}
      </div>
      <LoadState error={error} loading={loading}>
        {data && (
          <>
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead><tr>{head("Inspection", "id")}<th>Work order</th>{head("Site", "site_id")}<th>Equipment</th><th>Technician</th>{head("Completed", "completed_at")}<th>Checklist results</th><th>Status</th></tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id} className="is-clickable" onClick={() => nav.openWorkOrder(r.work_order.id)}>
                      <td className="strong">{r.reference}</td>
                      <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); nav.openWorkOrder(r.work_order.id); }}>{r.work_order.reference}</button></td>
                      <td><SiteCell site={r.site} onOpen={nav.openSite} /></td>
                      <td><AssetCell asset={r.asset} onOpen={nav.openAsset} /></td>
                      <td>{r.technician?.name || "—"}</td>
                      <td>{moment(r.completed_at) || <span className="ni-missing">In progress</span>}</td>
                      <td><span className="mm-meta">
                        {r.results.PASS ? <Badge tone="ok">{fmt(r.results.PASS)} pass</Badge> : null}{r.results.FAIL ? <Badge tone="bad">{fmt(r.results.FAIL)} fail</Badge> : null}{r.results.NA ? <Badge tone="neutral">{fmt(r.results.NA)} n/a</Badge> : null}
                        {Object.keys(r.results).length === 0 && "None recorded"}
                      </span></td>
                      <td><State value={r.state} /></td>
                      
                    </tr>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={8} className="empty-row">No inspection matches the current search and filters.</td></tr>}
                </tbody>
              </table>
            </div>
            <Pager data={data} total={data.total} noun="inspections" setPage={list.setPage} pageSize={list.pageSize} setPageSize={list.setPageSize} />
            <Composition value={data.composition} noun="inspections" />
            <p className="ni-note">Select an inspection to open its work order, where the checklist is completed and each result is shown. A submitted inspection is not an approval.</p>
          </>
        )}
      </LoadState>
    </section>
  );
}
