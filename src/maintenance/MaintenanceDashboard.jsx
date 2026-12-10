// Maintenance Dashboard: figures counted by the backend against the reference date. Every figure opens its list.
import React, { useState } from "react";
import { getDashboard, getOptions } from "./maintenanceApi.js";
import { Bars, Kpi, LoadState, Select, fmt, useLoad } from "../inventory/ui.jsx";
import { CommonFilters, Disclosure, compositionText, stateLabel } from "./mui.jsx";

const EMPTY = { region: "", equipmentType: "", recordType: "", dateFrom: "", dateTo: "" };
const bars = (counts, key) => Object.entries(counts || {}).map(([code, value]) => ({ label: key ? code : stateLabel(code), code, value })).sort((a, b) => b.value - a.value);

export default function MaintenanceDashboard({ nav }) {
  const [filters, setFilters] = useState(EMPTY);
  const options = useLoad(() => getOptions(), []).data;
  const { data: d, error, loading } = useLoad(() => getDashboard(filters), [filters]);
  const set = (key) => (value) => setFilters({ ...filters, [key]: value });
  const scope = { region: filters.region, equipmentType: filters.equipmentType, recordType: filters.recordType };
  const open = (page, extra) => nav.go(page, { ...scope, ...extra });
  const filtered = Object.values(filters).some(Boolean);

  return (
    <div className="mm-stack">
      <section className="card">
        <div className="ni-toolbar">
          <CommonFilters options={options} filters={filters} set={set} />
          <label className="mm-field is-check"><span>Due from</span><input className="mm-input" type="date" value={filters.dateFrom} onChange={(e) => set("dateFrom")(e.target.value)} /></label>
          <label className="mm-field is-check"><span>to</span><input className="mm-input" type="date" value={filters.dateTo} onChange={(e) => set("dateTo")(e.target.value)} /></label>
          {filtered && <button type="button" className="link-button" onClick={() => setFilters(EMPTY)}>Clear filters</button>}
        </div>
        {d && <p className="ni-note">Overdue and upcoming are measured against the reference date {d.reference_date}. Checklists and frequency references are reference content and are not counted here.</p>}
      </section>

      <LoadState error={error} loading={loading}>
        {d && (
          <>
            <Disclosure text={d.disclosure} />
            <div className="kpi-row is-card">
              <Kpi label="Scheduled maintenance" value={fmt(d.schedules.total)} sub={compositionText(d.composition.schedules)} />
              <Kpi label="Overdue" value={fmt(d.schedules.overdue)} sub="planned, past the due date" tone={d.schedules.overdue ? "bad" : undefined} />
              <Kpi label="Due on the reference date" value={fmt(d.schedules.due_today)} sub="planned" />
              <Kpi label="Upcoming, next 30 days" value={fmt(d.schedules.upcoming_30_days)} sub="planned" />
              <Kpi label="Completion rate" value={d.schedules.completion_rate === null ? "—" : `${d.schedules.completion_rate}%`}
                sub={d.schedules.completion_rate === null ? "nothing due to date" : `${fmt(d.schedules.completed_to_date)} of ${fmt(d.schedules.due_to_date)} due to date`} />
            </div>
            <div className="kpi-row is-card">
              <Kpi label="Work orders" value={fmt(d.work_orders.total)} sub={compositionText(d.composition.work_orders)} />
              <Kpi label="Inspections completed" value={fmt(d.inspections.completed)} sub={`${fmt(d.inspections.pending)} in progress`} />
              <Kpi label="Open defects" value={fmt(d.defects.open)} sub={`${fmt(d.defects.critical_open)} critical · ${fmt(d.defects.escalated)} escalated`} tone={d.defects.critical_open ? "bad" : undefined} />
              <Kpi label="Corrective actions pending" value={fmt(d.corrective_actions.pending)} sub={`${fmt(d.corrective_actions.overdue)} past the target date`} tone={d.corrective_actions.overdue ? "warn" : undefined} />
              <Kpi label="Awaiting manager approval" value={fmt(d.approvals.pending)} sub="submitted inspections" tone={d.approvals.pending ? "warn" : undefined} />
            </div>

            <div className="ni-grid">
              <section className="card">
                <div className="card-head"><div><h2>Schedules</h2><p>Select a line to open the schedules behind it.</p></div></div>
                <Bars unit="schedules" rows={[
                  { label: "Overdue", value: d.schedules.overdue, due: "overdue" },
                  { label: "Due on the reference date", value: d.schedules.due_today, due: "due_today" },
                  ...bars(d.schedules.by_state)
                ]} onSelect={(r) => open("mschedules", r.due ? { due: r.due } : { state: r.code })} />
              </section>
              <section className="card">
                <div className="card-head"><div><h2>Work orders by status</h2><p>{fmt(d.work_orders.open)} still open.</p></div></div>
                <Bars unit="work orders" rows={bars(d.work_orders.by_state)} onSelect={(r) => open("mworkorders", { state: r.code })} />
                <p className="ni-sub">By priority</p>
                <Bars unit="work orders" rows={bars(d.work_orders.by_priority, true).sort((a, b) => a.label.localeCompare(b.label))} onSelect={(r) => open("mworkorders", { priority: r.code })} />
              </section>
              <section className="card">
                <div className="card-head"><div><h2>Inspections</h2><p>Checklist results recorded: {Object.entries(d.inspections.results).map(([k, v]) => `${fmt(v)} ${k.toLowerCase()}`).join(" · ") || "none"}.</p></div></div>
                <Bars unit="inspections" rows={bars(d.inspections.by_state)} onSelect={(r) => open("minspections", { state: r.code })} />
                <p className="ni-sub">Approval decisions</p>
                <Bars unit="decisions" rows={bars(d.approvals.by_decision)} onSelect={(r) => open("mapprovals", { decision: r.code })} />
              </section>
              <section className="card">
                <div className="card-head"><div><h2>Defects and corrective actions</h2><p>Open defects by severity.</p></div></div>
                <Bars unit="open defects" rows={bars(d.defects.open_by_severity, true)} onSelect={(r) => open("mdefects", { severity: r.code, state: "open" })} />
                <p className="ni-sub">Corrective actions</p>
                <Bars unit="corrective actions" rows={[{ label: "Past the target date", value: d.corrective_actions.overdue, overdue: true }, ...bars(d.corrective_actions.by_state)]}
                  onSelect={(r) => open("mactions", r.overdue ? { overdue: "true" } : { state: r.code })} />
              </section>
            </div>

            <Performance title="Performance by region" rows={d.regions} first="Region" onOpen={(name) => nav.go("mworkorders", { ...scope, region: name })} />
            <Performance title="Performance by equipment type" rows={d.equipment_types} first="Equipment type" />

            <section className="card">
              <div className="card-head"><div><h2>Technician workload</h2><p>{fmt(d.technician_count)} technicians with work orders in this view; the busiest are listed.</p></div>
                <button type="button" className="link-button" onClick={() => nav.go("mtechs")}>Technician management</button></div>
              <div className="table-scroll">
                <table className="results-table ni-table">
                  <thead><tr><th>Technician</th><th>Region</th><th className="num">Open</th><th className="num">Awaiting approval</th><th className="num">Approved</th><th className="num">Work orders</th></tr></thead>
                  <tbody>
                    {d.technicians.map((t) => (
                      <tr key={t.id} className="is-clickable" onClick={() => nav.go("mworkorders", { ...scope, technicianId: String(t.id) })}>
                        <td className="strong">{t.name}</td><td>{t.region || "—"}</td><td className="num">{fmt(t.open)}</td><td className="num">{fmt(t.awaiting_approval)}</td><td className="num">{fmt(t.approved)}</td><td className="num">{fmt(t.total)}</td>
                      </tr>
                    ))}
                    {d.technicians.length === 0 && <tr><td colSpan={6} className="empty-row">No work order is assigned in this view.</td></tr>}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}
      </LoadState>
    </div>
  );
}

function Performance({ title, rows, first, onOpen }) {
  return (
    <section className="card">
      <div className="card-head"><div><h2>{title}</h2><p>Work orders, schedules past their due date and open defects.</p></div></div>
      <div className="table-scroll">
        <table className="results-table ni-table">
          <thead><tr><th>{first}</th><th className="num">Work orders</th><th className="num">Open</th><th className="num">Awaiting approval</th><th className="num">Approved</th><th className="num">Overdue schedules</th><th className="num">Open defects</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.name} className={onOpen ? "is-clickable" : ""} onClick={onOpen ? () => onOpen(r.name) : undefined}>
                <td className="strong">{r.name || "Not stated"}</td><td className="num">{fmt(r.work_orders)}</td><td className="num">{fmt(r.open)}</td><td className="num">{fmt(r.awaiting_approval)}</td>
                <td className="num">{fmt(r.approved)}</td><td className="num">{fmt(r.overdue_schedules)}</td><td className="num">{fmt(r.open_defects)}</td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={7} className="empty-row">No maintenance records in this view.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}
