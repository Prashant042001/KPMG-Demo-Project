// Maintenance of one site or one equipment asset, shown inside the inventory pages: schedule, work orders, open
// defects and (for an asset) the checklist that applies. Every figure opens the list behind it.
import React from "react";
import { CalendarClock } from "lucide-react";
import { getAssetMaintenance, getSiteMaintenance } from "./maintenanceApi.js";
import { Kpi, LoadState, fmt, useLoad } from "../inventory/ui.jsx";
import { Disclosure, Prov, Severity, State, compositionText } from "./mui.jsx";

export function SiteMaintenance({ siteId, nav }) {
  const state = useLoad(() => getSiteMaintenance(siteId), [siteId]);
  return <Panel {...state} nav={nav} scope={{ siteId: String(siteId) }} title="Site maintenance overview" withAsset />;
}

export function AssetMaintenance({ assetId, nav }) {
  const state = useLoad(() => getAssetMaintenance(assetId), [assetId]);
  return <Panel {...state} nav={nav} scope={{ assetId: String(assetId) }} title="Maintenance" />;
}

function Panel({ data: m, error, loading, nav, scope, title, withAsset }) {
  return (
    <div className="mm-section">
      <div className="mm-section-head"><h3><CalendarClock size={14} /> {title}</h3></div>
      <LoadState error={error} loading={loading}>
        {m && (
          <>
            {m.note && <p className="ni-note">{m.note}</p>}
            {!m.has_records ? (
              <p className="ni-note">No maintenance schedule, work order or defect is recorded{withAsset ? " for this site" : " for this equipment record"}.{nav ? " A manager can plan one under Preventive Maintenance or raise a work order under Work Orders." : ""}</p>
            ) : (
              <>
                <div className="kpi-row">
                  <Kpi label="Schedules" value={fmt(m.schedules.total)} sub={compositionText(m.composition.schedules)} />
                  <Kpi label="Overdue" value={fmt(m.schedules.overdue)} sub={`against ${m.reference_date}`} tone={m.schedules.overdue ? "bad" : undefined} />
                  <Kpi label="Next due" value={m.schedules.next_due || "—"} sub={m.schedules.last_completed ? `last completed ${m.schedules.last_completed}` : "none completed"} />
                  <Kpi label="Work orders" value={fmt(m.work_orders.total)} sub={`${fmt(m.inspections.total)} inspections`} />
                  <Kpi label="Open defects" value={fmt(m.defects.open)} sub={`${fmt(m.corrective_actions.open)} corrective actions open`} tone={m.defects.open ? "warn" : undefined} />
                </div>
                {nav && (
                  <div className="mm-actions">
                    <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mschedules", scope)}>Schedules</button>
                    <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mworkorders", scope)}>Work order history</button>
                    <button type="button" className="button button-outline button-sm" onClick={() => nav.go("minspections", scope)}>Inspection history</button>
                    <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mdefects", scope)}>Defects</button>
                    <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mactions", scope)}>Corrective actions</button>
                  </div>
                )}
                <div className="ni-pair">
                  <div>
                    <p className="ni-sub">Next schedules</p>
                    <Rows empty="Nothing is planned." rows={m.upcoming_schedules.map((s) => ({
                      key: s.id, onClick: nav && s.work_order ? () => nav.openWorkOrder(s.work_order.id) : null,
                      cells: [s.due_date, withAsset && s.asset ? `${s.asset.equipment_type.name} ${s.asset.asset_ref}` : s.reference, <span className="mm-meta"><State value={s.timing === "overdue" ? "overdue" : s.state} /><Prov value={s.provenance} /></span>]
                    }))} />
                  </div>
                  <div>
                    <p className="ni-sub">Recent work orders</p>
                    <Rows empty="No work order is recorded." rows={m.recent_work_orders.map((w) => ({
                      key: w.id, onClick: nav ? () => nav.openWorkOrder(w.id) : null,
                      cells: [w.reference, withAsset && w.asset ? `${w.asset.equipment_type.name} · ${w.planned_date || ""}` : w.planned_date, <span className="mm-meta"><State value={w.state} /><Prov value={w.provenance} /></span>]
                    }))} />
                  </div>
                </div>
                {m.open_defects.length > 0 && (
                  <div>
                    <p className="ni-sub">Open defects</p>
                    <Rows rows={m.open_defects.map((d) => ({
                      key: d.id, onClick: nav ? () => nav.openDefect(d.id) : null,
                      cells: [d.reference, <Severity value={d.severity} />, d.description]
                    }))} />
                  </div>
                )}
              </>
            )}
            {m.checklist && (
              <details className="ni-details">
                <summary>Checklist that applies to this equipment type: {m.checklist.equipment_name} (version {m.checklist.version}, {m.checklist.items.length} checks)</summary>
                <ol className="ni-list">{m.checklist.items.filter((i) => i.is_active).map((i) => <li key={i.id}><b>{i.parameter}</b>{i.acceptance_criteria ? ` · ${i.acceptance_criteria}` : ""}</li>)}</ol>
                <p className="ni-note">Reference content. It says what an inspection covers; it is not a record that one was performed.</p>
              </details>
            )}
          </>
        )}
      </LoadState>
    </div>
  );
}

function Rows({ rows, empty }) {
  if (rows.length === 0) return <p className="ni-note">{empty}</p>;
  return (
    <div className="table-scroll">
      <table className="results-table ni-table">
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} className={r.onClick ? "is-clickable" : ""} onClick={r.onClick || undefined}>
              {r.cells.map((cell, i) => <td key={i} className={i === 0 ? "strong" : i === 2 && typeof cell === "string" ? "wrap" : ""}>{cell || "—"}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
