// Site Maintenance 360: the complete maintenance position of one site on one page. Every figure is counted for
// the selected site only, from the same data the site PDF report is built from.
import React, { useEffect, useState } from "react";
import { Boxes, CalendarClock, ClipboardCheck, FileDown, History as HistoryIcon, ListChecks, MapPin, Plus, Radar, Stamp, TriangleAlert, Wrench } from "lucide-react";
import { SiteMap } from "../inventory/SiteDetails.jsx";
import { Kpi, LoadState, fmt, useLoad, words } from "../inventory/ui.jsx";
import { getSiteReport, useActingUser } from "./maintenanceApi.js";
import { Severity, State, canAct, day, moment, stateLabel } from "./mui.jsx";
import { SiteLine, SitePicker, SiteReportDialog, asSite } from "./SiteReports.jsx";

const unit = (e) => (e ? `${e.type} · ${e.reference}` : "Site level");
const counts = (map, empty) => {
  const entries = Object.entries(map || {}).sort((a, b) => b[1] - a[1]);
  return entries.length ? entries.map(([code, n]) => `${fmt(n)} ${stateLabel(code).toLowerCase()}`).join(" · ") : empty;
};

function List({ title, icon: Icon, rows, empty, more, onMore }) {
  return (
    <section className="card s360-list">
      <div className="card-head">
        <div><h2><Icon size={15} /> {title}</h2></div>
        {onMore && <button type="button" className="button button-outline button-sm" onClick={onMore}>{more}</button>}
      </div>
      {rows.length === 0 ? <p className="ni-note">{empty}</p> : (
        <ul className="s360-rows">
          {rows.map((r) => (
            <li key={r.key}>
              {r.onClick ? <button type="button" className="link-button" onClick={r.onClick}>{r.title}</button> : <b>{r.title}</b>}
              <span>{r.text}</span>
              <span className="s360-end">{r.end}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function Site360({ nav, siteId, onSelect }) {
  const user = useActingUser();
  const [dialog, setDialog] = useState(null);
  const { data: r, error, loading } = useLoad(() => (siteId ? getSiteReport(siteId, { kind: "complete", period: "all" }) : Promise.resolve(null)), [siteId]);
  useEffect(() => setDialog(null), [siteId]);

  if (!siteId) {
    return (
      <section className="card">
        <div className="card-head"><div><h2><Radar size={15} /> Site Maintenance 360</h2><p>Select a site to see its equipment, schedule, work orders, inspections, defects, corrective actions and approvals together.</p></div></div>
        <SitePicker value={null} onChange={(s) => s && onSelect(s.id)} autoFocus />
      </section>
    );
  }
  if (!r) return <LoadState error={error} loading={loading} />;

  const site = asSite(r.site);
  const s = r.summary;
  const scope = { siteId: String(r.site.id) };
  const manager = canAct(user, "manager");
  const upcoming = r.schedules.filter((x) => x.timing === "upcoming" || x.timing === "due_today").sort((a, b) => (a.due_date || "").localeCompare(b.due_date || ""));
  const overdue = r.schedules.filter((x) => x.timing === "overdue").sort((a, b) => (a.due_date || "").localeCompare(b.due_date || ""));
  const openDefects = r.defects.filter((d) => !["closed", "resolved", "cancelled"].includes(d.state));
  const actions = r.defects.flatMap((d) => d.actions.map((a) => ({ ...a, defect: d })));
  const pendingActions = actions.filter((a) => !["completed", "verified", "closed", "cancelled"].includes(a.state));
  const types = Object.entries(r.equipment.reduce((acc, e) => ({ ...acc, [e.type]: (acc[e.type] || 0) + 1 }), {})).sort((a, b) => b[1] - a[1]);
  const conditions = r.equipment.filter((e) => e.condition).length;
  const pdf = (kind) => setDialog({ site, kind, period: "all" });

  return (
    <div className="mm-stack">
      <section className="card s360-head">
        <SiteLine site={site} />
        <div className="mm-actions">
          <button type="button" className="button button-outline button-sm" onClick={() => onSelect(null)}>Change site</button>
          <button type="button" className="button button-outline button-sm" onClick={() => nav.openSite(r.site.id)}>Site details</button>
          <button type="button" className="button button-primary button-sm" onClick={() => pdf("complete")}><FileDown size={13} /> Generate site maintenance PDF</button>
        </div>
      </section>

      <div className="kpi-row is-card">
        <Kpi label="Equipment records" value={fmt(s.equipment_records)} sub={`${fmt(s.equipment_verified)} verified on site`} />
        <Kpi label="Upcoming maintenance" value={fmt(s.schedules_upcoming)} sub={s.next_due ? `next due ${s.next_due}` : "nothing planned"} />
        <Kpi label="Overdue maintenance" value={fmt(s.schedules_overdue)} sub={`against ${r.reference_date}`} tone={s.schedules_overdue ? "bad" : undefined} />
        <Kpi label="Work orders" value={fmt(s.work_orders)} sub={`${fmt(s.work_orders_open)} open`} />
        <Kpi label="Inspections" value={fmt(s.inspections)} sub={`${fmt(s.checks_passed)} checks passed · ${fmt(s.checks_failed)} failed`} />
        <Kpi label="Open defects" value={fmt(s.defects_open)} sub={`${fmt(s.defects_critical_open)} critical`} tone={s.defects_critical_open ? "bad" : s.defects_open ? "warn" : undefined} />
        <Kpi label="Pending corrective actions" value={fmt(s.corrective_actions_pending)} sub={`${fmt(s.corrective_actions_overdue)} past target date`} tone={s.corrective_actions_overdue ? "bad" : undefined} />
        <Kpi label="Pending approvals" value={fmt(s.approvals_pending)} sub={`of ${fmt(s.approvals)} submissions`} tone={s.approvals_pending ? "warn" : undefined} />
      </div>

      <section className="card">
        <div className="card-head"><div><h2>Quick actions</h2><p>{user ? `Open to ${user.name} (${user.role}).` : "Viewing only. Choose who is acting above to see the actions of that role."}</p></div></div>
        <div className="mm-actions">
          <button type="button" className="button button-outline button-sm" onClick={() => nav.openSite(r.site.id)}><Boxes size={13} /> View equipment</button>
          <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mschedules", scope)}><CalendarClock size={13} /> View schedules</button>
          {manager && <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mworkorders", { ...scope, _action: "create" })}><Plus size={13} /> Create work order</button>}
          <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mworkorders", scope)}><Wrench size={13} /> Open work orders</button>
          <button type="button" className="button button-outline button-sm" onClick={() => nav.go("minspections", scope)}><ClipboardCheck size={13} /> View inspections</button>
          <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mdefects", scope)}><TriangleAlert size={13} /> View defects</button>
          <button type="button" className="button button-outline button-sm" onClick={() => pdf("last")}><HistoryIcon size={13} /> Last Maintenance Report</button>
        </div>
      </section>

      <div className="ni-split">
        <section className="card">
          <div className="card-head"><div><h2><MapPin size={15} /> Site and location</h2></div></div>
          {r.site.latitude !== null
            ? <SiteMap latitude={r.site.latitude} longitude={r.site.longitude} label={r.site.name || r.site.site_id} />
            : <div className="empty-state"><b>Not shown on the map</b><p>No validated coordinates are held for this site.</p></div>}
          <dl className="sr-review">
            <div><dt>Operator</dt><dd>{r.site.operator || "Not recorded"}</dd></div>
            <div><dt>Region</dt><dd>{r.site.region || "Not recorded"}</dd></div>
            <div><dt>Site type</dt><dd>{r.site.site_type || "Not recorded"}</dd></div>
            <div><dt>Technologies</dt><dd>{r.site.technologies.length ? r.site.technologies.join(", ") : "Not recorded"}</dd></div>
            <div><dt>Site record</dt><dd>{r.site.is_verified ? "Verified" : "Not verified"}</dd></div>
          </dl>
        </section>

        <section className="card">
          <div className="card-head">
            <div><h2><Boxes size={15} /> Equipment</h2><p>{fmt(s.equipment_records)} records · {fmt(s.equipment_verified)} verified on site · condition recorded on {fmt(conditions)}</p></div>
            <button type="button" className="button button-outline button-sm" onClick={() => nav.openSite(r.site.id)}>View equipment</button>
          </div>
          {r.equipment.length === 0 ? <p className="ni-note">No equipment record is held for this site.</p> : (
            <>
              <p className="ni-note">{types.map(([name, n]) => `${fmt(n)} ${name}`).join(" · ")}</p>
              <div className="table-scroll s360-table">
                <table className="results-table ni-table">
                  <thead><tr><th>Equipment ID</th><th>Type</th><th>Manufacturer</th><th className="num">Schedules</th><th className="num">Work orders</th><th className="num">Open defects</th><th>Last inspection</th></tr></thead>
                  <tbody>
                    {r.equipment.map((e) => (
                      <tr key={e.id}>
                        <td><button type="button" className="link-button" onClick={() => nav.openAsset(e.id)}>{e.reference}</button></td>
                        <td>{e.type}</td>
                        <td>{e.manufacturer || <span className="ni-missing">Not recorded</span>}</td>
                        <td className="num">{fmt(e.maintenance.schedules)}</td>
                        <td className="num">{fmt(e.maintenance.work_orders)}</td>
                        <td className="num">{fmt(e.maintenance.open_defects)}</td>
                        <td>{day(e.maintenance.last_inspection) || <span className="ni-missing">None recorded</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      </div>

      <section className="card">
        <div className="card-head">
          <div><h2><HistoryIcon size={15} /> Latest maintenance</h2><p>The most recent recorded maintenance activity of the site.</p></div>
          {r.latest && <button type="button" className="button button-outline button-sm" onClick={() => pdf("last")}><FileDown size={13} /> Last Maintenance Report</button>}
        </div>
        {r.latest ? (
          <p className="s360-latest">
            <button type="button" className="link-button" onClick={() => nav.openWorkOrder(r.latest.work_order_id)}>{r.latest.work_order}</button>
            <span>{moment(r.latest.at) || "Date not recorded"} · {unit(r.latest.equipment)} · {r.latest.technician || "No technician recorded"}</span>
            <State value={r.latest.state} />
          </p>
        ) : <p className="ni-note">{r.message || "No maintenance activity is recorded for this site."}</p>}
      </section>

      <div className="ni-split">
        <List title="Overdue maintenance" icon={CalendarClock} more="All schedules" onMore={() => nav.go("mschedules", { ...scope, due: "overdue" })}
          empty={`No schedule of this site is overdue against ${r.reference_date}.`}
          rows={overdue.slice(0, 6).map((x) => ({ key: x.reference, title: x.reference, text: `${unit(x.equipment)} · due ${x.due_date}`, end: <State value="overdue" /> }))} />
        <List title="Upcoming maintenance" icon={CalendarClock} more="All schedules" onMore={() => nav.go("mschedules", scope)}
          empty="No maintenance is planned ahead for this site."
          rows={upcoming.slice(0, 6).map((x) => ({ key: x.reference, title: x.reference, text: `${unit(x.equipment)} · ${x.frequency || words(x.maintenance_type)}`, end: x.due_date }))} />
        <List title="Work order history" icon={Wrench} more={`All ${fmt(s.work_orders)}`} onMore={() => nav.go("mworkorders", scope)}
          empty="No work order is recorded for this site."
          rows={r.work_orders.slice(0, 6).map((o) => ({ key: o.reference, title: o.reference, onClick: () => nav.openWorkOrder(o.id), text: `${unit(o.equipment)} · ${o.planned_date || "no planned date"} · ${o.technician || "unassigned"}`, end: <State value={o.state} /> }))} />
        <List title="Inspection history" icon={ClipboardCheck} more={`All ${fmt(s.inspections)}`} onMore={() => nav.go("minspections", scope)}
          empty="No inspection is recorded for this site."
          rows={r.inspections.slice(0, 6).map((i) => ({ key: i.reference, title: i.reference, text: `${unit(i.equipment)} · ${day(i.completed_at || i.started_at) || "no date"}`, end: `${fmt(i.passed)} passed · ${fmt(i.failed)} failed` }))} />
        <List title="Open defects" icon={TriangleAlert} more={`All ${fmt(s.defects)}`} onMore={() => nav.go("mdefects", scope)}
          empty="No defect is open at this site."
          rows={openDefects.slice(0, 6).map((d) => ({ key: d.reference, title: d.reference, text: `${unit(d.equipment)} · ${d.description || "no description"}`, end: <Severity value={d.severity} /> }))} />
        <List title="Corrective action status" icon={ListChecks} more="All corrective actions" onMore={() => nav.go("mactions", scope)}
          empty={actions.length ? "Every corrective action of this site is complete." : "No corrective action is recorded for this site."}
          rows={pendingActions.slice(0, 6).map((a) => ({ key: a.reference, title: a.reference, text: `${a.defect.reference} · ${a.assigned_to || "unassigned"} · target ${a.target_date || "not set"}`, end: <State value={a.overdue ? "overdue" : a.state} /> }))} />
      </div>

      <section className="card">
        <div className="card-head">
          <div><h2><Stamp size={15} /> Approval history</h2><p>{counts(s.approvals_by_decision, "No work of this site has been submitted for approval.")}. Work awaiting a decision is not approved work.</p></div>
          <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mapprovals", { ...scope, decision: "" })}>All approvals</button>
        </div>
        {r.approvals.length > 0 && (
          <div className="table-scroll">
            <table className="results-table ni-table">
              <thead><tr><th>Work order</th><th>Submitted by</th><th>Submitted</th><th>Manager</th><th>Decision</th><th>Decided</th></tr></thead>
              <tbody>
                {r.approvals.slice(0, 8).map((a) => (
                  <tr key={a.reference}>
                    <td>{a.work_order}</td><td>{a.submitted_by || "—"}</td><td>{moment(a.submitted_at) || "—"}</td><td>{a.manager || "—"}</td>
                    <td><State value={a.decision} /></td><td>{moment(a.decided_at) || <span className="ni-missing">Not decided</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <p className="mm-disclosure">{r.source_note}</p>
      {dialog && <SiteReportDialog initial={dialog} onClose={() => setDialog(null)} />}
    </div>
  );
}
