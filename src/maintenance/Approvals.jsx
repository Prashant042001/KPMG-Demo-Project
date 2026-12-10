// Approvals: submitted inspections awaiting a manager, and the decisions already recorded.
import React from "react";
import { getApprovals, getOptions, useActingUser } from "./maintenanceApi.js";
import { Badge, LoadState, Pager, Select, useLoad } from "../inventory/ui.jsx";
import { AssetCell, CommonFilters, Composition, Prov, SearchBox, SiteCell, State, canAct, moment, stateLabel } from "./mui.jsx";
import { useList } from "./lists.jsx";

const EMPTY = { region: "", equipmentType: "", recordType: "", decision: "pending", managerId: "" };

export default function Approvals({ nav, preset, onPresetUsed }) {
  const user = useActingUser();
  const list = useList(EMPTY, "", "desc", preset, onPresetUsed);
  const options = useLoad(() => getOptions(), []).data;
  const { data, error, loading } = useLoad(() => getApprovals({ ...list.params, order: list.sorting.order }), list.deps);
  const rows = data?.items || [];
  const manager = canAct(user, "manager");
  return (
    <section className="card">
      <div className="ni-toolbar"><SearchBox search={list.search} placeholder="Search by work order, Site ID, site name or equipment" /></div>
      <div className="ni-toolbar">
        <Select value={list.filters.decision} onChange={list.set("decision")} label="Decision">
          <option value="">Any decision</option>
          {(options?.states.approval || ["pending", "approved", "rejected", "returned"]).map((s) => <option key={s} value={s}>{s === "pending" ? "Pending manager approval" : stateLabel(s)}</option>)}
        </Select>
        <Select value={list.filters.managerId} onChange={list.set("managerId")} label="Manager">
          <option value="">Any manager</option>
          {(options?.managers || []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </Select>
        <Select value={list.sorting.order} onChange={(v) => list.sortBy("", v)} label="Order">
          <option value="desc">Newest first</option><option value="asc">Oldest first</option>
        </Select>
        <CommonFilters options={options} filters={list.filters} set={list.set} />
        {list.filtered && <button type="button" className="link-button" onClick={list.clear}>Clear filters</button>}
      </div>
      <LoadState error={error} loading={loading}>
        {data && (
          <>
            {data.note && <p className="ni-note">{data.note}</p>}
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead><tr><th>Work order</th><th>Site</th><th>Equipment</th><th>Technician</th><th>Inspection completed</th><th>Failed checks</th><th>Decision</th><th>Manager</th><th /></tr></thead>
                <tbody>
                  {rows.map((a) => (
                    <tr key={a.id} className="is-clickable" onClick={() => nav.openWorkOrder(a.work_order.id)}>
                      <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); nav.openWorkOrder(a.work_order.id); }}>{a.work_order.reference}</button></td>
                      <td><SiteCell site={a.site} onOpen={nav.openSite} /></td>
                      <td><AssetCell asset={a.asset} onOpen={nav.openAsset} /></td>
                      <td>{a.technician?.name || "—"}</td>
                      <td>{moment(a.inspection_completed_at) || "—"}</td>
                      <td>{a.failed_checks ? <Badge tone="bad">{a.failed_checks}</Badge> : "None"}</td>
                      <td><State value={a.decision} />{a.rejection_reason && <small className="mm-table-note"> {a.rejection_reason}</small>}</td>
                      <td>{a.manager?.name || "—"}{a.decided_at ? ` · ${moment(a.decided_at)}` : ""}</td>
                      
                      <td>{a.decision === "pending" && manager ? <span className="link-button">Review and decide</span> : <span className="link-button">Open</span>}</td>
                    </tr>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={9} className="empty-row">No approval matches the current search and filters.</td></tr>}
                </tbody>
              </table>
            </div>
            <Pager data={data} total={data.total} noun="approvals" setPage={list.setPage} pageSize={list.pageSize} setPageSize={list.setPageSize} />
            <Composition value={data.composition} noun="approvals" />
            <p className="ni-note">The decision is recorded on the work order, where the inspection results, defects and evidence are shown. Approve, return for rework or reject; a reason is required to return or reject.</p>
          </>
        )}
      </LoadState>
    </section>
  );
}
