// Work Orders: the list, a form to raise one, and the detail page of the selected order.
import React, { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { createWorkOrder, getOptions, getWorkOrders, useActingUser } from "./maintenanceApi.js";
import { LoadState, Pager, Select, SortTh, useLoad, words } from "../inventory/ui.jsx";
import { AssetCell, CommonFilters, Composition, Form, Prov, SearchBox, SiteCell, State, canAct, stateLabel, useAction } from "./mui.jsx";
import { SiteAssetPicker, useList } from "./lists.jsx";
import WorkOrderDetail from "./WorkOrderDetail.jsx";

const EMPTY = { region: "", equipmentType: "", recordType: "", state: "", priority: "", technicianId: "", unassigned: "", siteId: "", assetId: "" };

export default function WorkOrders({ nav, preset, onPresetUsed, action: opening, orderId, onSelect }) {
  const user = useActingUser();
  const list = useList(EMPTY, "planned_date", "desc", preset, onPresetUsed);
  const options = useLoad(() => getOptions(), []).data;
  const { data, error, loading } = useLoad(() => getWorkOrders(list.params), list.deps);
  const [creating, setCreating] = useState(false);
  useEffect(() => { if (opening === "create" && canAct(user, "manager")) setCreating(true); }, [opening]);
  const [target, setTarget] = useState({ site: null, assetId: "" });
  const action = useAction((made) => { setCreating(false); setTarget({ site: null, assetId: "" }); list.reload(); onSelect(made.id); });
  const head = (label, column) => <SortTh label={label} column={column} {...list.sorting} onSort={list.sortBy} />;

  if (orderId) return <WorkOrderDetail orderId={orderId} nav={nav} onBack={() => { onSelect(null); list.reload(); }} />;

  const rows = data?.items || [];
  const technicians = (options?.technicians || []).filter((t) => t.is_active);
  return (
    <section className="card">
      <div className="ni-toolbar">
        <SearchBox search={list.search} placeholder="Search by work order, Site ID, site name or equipment" />
        {canAct(user, "manager") && <button type="button" className="button button-primary button-sm" onClick={() => setCreating(!creating)}><Plus size={13} /> New work order</button>}
      </div>
      {creating && (
        <div className="mm-form">
          <p className="ni-sub">New work order</p>
          <SiteAssetPicker value={target} onChange={setTarget} />
          <Form busy={action.busy} error={action.error} submit="Raise work order" onCancel={() => setCreating(false)}
            initial={{ work_type: "PREVENTIVE_MAINTENANCE", priority: "P3", planned_date: options?.reference_date || "" }}
            fields={[
              { name: "work_type", label: "Work type", type: "select", required: true, options: (options?.work_types || []).map((w) => ({ value: w, label: words(w.toLowerCase()) })) },
              { name: "priority", label: "Priority", type: "select", required: true, options: options?.priorities || [] },
              { name: "planned_date", label: "Planned date", type: "date", required: true },
              { name: "due_date", label: "Due date", type: "date" },
              { name: "technician_id", label: "Assign to", type: "select", numeric: true, placeholder: "Assign later", options: technicians.map((t) => ({ value: t.id, label: `${t.name}${t.region ? ` · ${t.region}` : ""}` })) },
              { name: "description", label: "Work description", type: "textarea" }
            ]}
            onSubmit={(body) => target.site && action.run(() => createWorkOrder({ ...body, site_id: target.site.id, ...(target.assetId ? { asset_id: Number(target.assetId) } : {}) }))} />
          {!target.site && <p className="ni-note">Choose the site first.</p>}
        </div>
      )}
      <div className="ni-toolbar">
        <Select value={list.filters.state} onChange={list.set("state")} label="Status">
          <option value="">Any status</option>
          {(options?.states.work_order || []).map((s) => <option key={s} value={s}>{stateLabel(s)}</option>)}
        </Select>
        <Select value={list.filters.priority} onChange={list.set("priority")} label="Priority">
          <option value="">Any priority</option>
          {(options?.priorities || []).map((p) => <option key={p} value={p}>Priority {p}</option>)}
        </Select>
        <Select value={list.filters.technicianId} onChange={list.set("technicianId")} label="Technician">
          <option value="">Any technician</option>
          {(options?.technicians || []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </Select>
        <Select value={list.filters.unassigned} onChange={list.set("unassigned")} label="Assignment">
          <option value="">Assigned or not</option>
          <option value="true">Unassigned only</option>
        </Select>
        <CommonFilters options={options} filters={list.filters} set={list.set} />
        {(list.filters.siteId || list.filters.assetId) && <span className="badge is-brand">One {list.filters.assetId ? "asset" : "site"} only</span>}
        {list.filtered && <button type="button" className="link-button" onClick={list.clear}>Clear filters</button>}
      </div>
      <LoadState error={error} loading={loading}>
        {data && (
          <>
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead><tr>{head("Work order", "id")}{head("Site", "site_id")}<th>Equipment</th><th>Work type</th>{head("Priority", "priority")}{head("Planned", "planned_date")}<th>Technician</th>{head("Status", "state")}</tr></thead>
                <tbody>
                  {rows.map((w) => (
                    <tr key={w.id} className="is-clickable" onClick={() => onSelect(w.id)}>
                      <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); onSelect(w.id); }}>{w.reference}</button></td>
                      <td><SiteCell site={w.site} onOpen={nav.openSite} /></td>
                      <td><AssetCell asset={w.asset} onOpen={nav.openAsset} /></td>
                      <td>{w.work_type ? words(w.work_type.toLowerCase()) : "—"}</td>
                      <td>{w.priority || "—"}</td>
                      <td>{w.planned_date || "—"}</td>
                      <td>{w.technician?.name || <span className="ni-missing">Unassigned</span>}</td>
                      <td><State value={w.state} /></td>
                      
                    </tr>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={8} className="empty-row">No work order matches the current search and filters.</td></tr>}
                </tbody>
              </table>
            </div>
            <Pager data={data} total={data.total} noun="work orders" setPage={list.setPage} pageSize={list.pageSize} setPageSize={list.setPageSize} />
            <Composition value={data.composition} noun="work orders" />
          </>
        )}
      </LoadState>
    </section>
  );
}
