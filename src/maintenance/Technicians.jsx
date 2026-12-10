// Technician Management: the directory with workload, one technician's work and assignment history, and the managers.
import React, { useState } from "react";
import { Plus } from "lucide-react";
import { createTechnician, createUser, getOptions, getTechnician, getTechnicians, updateTechnician, useActingUser } from "./maintenanceApi.js";
import { Badge, LoadState, Select, fmt, useLoad, words } from "../inventory/ui.jsx";
import { ActionError, Composition, Disclosure, Form, History, Prov, SearchBox, State, canAct, moment, useAction, useSearch } from "./mui.jsx";

export default function Technicians({ nav }) {
  const user = useActingUser();
  const admin = canAct(user);
  const search = useSearch();
  const [filters, setFilters] = useState({ region: "", active: "" });
  const [version, setVersion] = useState(0);
  const [selected, setSelected] = useState(null);
  const [panel, setPanel] = useState(null);
  const options = useLoad(() => getOptions(), [version]).data;
  const { data, error, loading } = useLoad(() => getTechnicians({ ...filters, q: search.q }), [filters, search.q, version]);
  const action = useAction(() => { setPanel(null); setVersion((v) => v + 1); });
  const set = (key) => (value) => setFilters({ ...filters, [key]: value });
  const skills = (options?.equipment_types || []).map((t) => t.code);
  const rows = data?.items || [];
  return (
    <div className="mm-stack">
      <section className="card">
        <div className="ni-toolbar">
          <SearchBox search={search} placeholder="Search by technician name" />
          {admin && <button type="button" className="button button-outline button-sm" onClick={() => { action.clear(); setPanel(panel === "user" ? null : "user"); }}><Plus size={13} /> New manager or administrator</button>}
          {admin && <button type="button" className="button button-primary button-sm" onClick={() => { action.clear(); setPanel(panel === "technician" ? null : "technician"); }}><Plus size={13} /> New technician</button>}
        </div>
        {panel === "technician" && <TechnicianForm title="New technician" regions={options?.regions || []} skills={skills} busy={action.busy} error={action.error} onCancel={() => setPanel(null)}
          onSubmit={(body) => action.run(() => createTechnician(body))} />}
        {panel === "user" && <Form title="New manager or administrator" busy={action.busy} error={action.error} submit="Add user" onCancel={() => setPanel(null)}
          note="The user appears in the Acting as list. This names users for the audit history; it is not an account with a password."
          fields={[{ name: "name", label: "Name", required: true }, { name: "role", label: "Role", type: "select", required: true, placeholder: "Choose", options: ["manager", "administrator"] }]}
          onSubmit={(body) => action.run(() => createUser(body))} />}
        <div className="ni-toolbar">
          <Select value={filters.region} onChange={set("region")} label="Region">
            <option value="">All regions</option>
            {(options?.regions || []).map((r) => <option key={r} value={r}>{r}</option>)}
          </Select>
          <Select value={filters.active} onChange={set("active")} label="Active">
            <option value="">Active or not</option><option value="true">Active</option><option value="false">Inactive</option>
          </Select>
        </div>
        <LoadState error={error} loading={loading}>
          {data && (
            <>
              <div className="table-scroll">
                <table className="results-table ni-table">
                  <thead><tr><th>Technician</th><th>Region</th><th>Skills</th><th className="num">Open</th><th className="num">Awaiting approval</th><th className="num">Rework</th><th className="num">Approved</th><th className="num">Work orders</th><th className="num">Defects found</th><th>Status</th></tr></thead>
                  <tbody>
                    {rows.map((t) => (
                      <tr key={t.id} className={`is-clickable ${selected === t.id ? "is-selected" : ""}`} onClick={() => setSelected(t.id)}>
                        <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); setSelected(t.id); }}>{t.name}</button></td>
                        <td>{t.region || <span className="ni-missing">Not stated</span>}</td>
                        <td className="wrap">{t.skills.length ? t.skills.map(words).join(", ") : <span className="ni-missing">Not recorded</span>}</td>
                        <td className="num">{fmt(t.open)}</td><td className="num">{fmt(t.awaiting_approval)}</td><td className="num">{fmt(t.rework)}</td><td className="num">{fmt(t.approved)}</td><td className="num">{fmt(t.work_orders)}</td><td className="num">{fmt(t.defects_found)}</td>
                        <td>{t.is_active ? <Badge tone="ok">Active</Badge> : <Badge tone="neutral">Inactive</Badge>}</td>
                      </tr>
                    ))}
                    {rows.length === 0 && <tr><td colSpan={10} className="empty-row">No technician matches.</td></tr>}
                  </tbody>
                </table>
              </div>
              <p className="ni-note">{fmt(data.matching)} of {fmt(data.total)} technicians. {fmt(data.unassigned_open_work_orders)} open work orders have no technician{data.unassigned_open_work_orders ? <> — <button type="button" className="link-button inline" onClick={() => nav.go("mworkorders", { unassigned: "true" })}>open them to assign</button></> : ""}.</p>
              <Composition value={data.composition} noun="technicians" />
            </>
          )}
        </LoadState>
      </section>

      {selected && <TechnicianDetail key={selected} technicianId={selected} admin={admin} nav={nav} regions={options?.regions || []} skills={skills} onClose={() => setSelected(null)} onChanged={() => setVersion((v) => v + 1)} />}

      {data && (
        <section className="card">
          <div className="card-head"><div><h2>Managers</h2><p>Managers decide submitted work orders. The decisions counted are those each has recorded.</p></div></div>
          <div className="table-scroll">
            <table className="results-table ni-table">
              <thead><tr><th>Manager</th><th>Approval role</th><th className="num">Decisions recorded</th></tr></thead>
              <tbody>
                {data.managers.map((m) => <tr key={m.id} className="is-clickable" onClick={() => nav.go("mapprovals", { decision: "", managerId: String(m.id) })}><td className="strong">{m.name}</td><td>{m.approval_role || "—"}</td><td className="num">{fmt(m.decisions)}</td></tr>)}
                {data.managers.length === 0 && <tr><td colSpan={3} className="empty-row">No manager is recorded.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

// Region and skills of a technician. Skills are equipment types, ticked one by one.
function TechnicianForm({ title, initial = {}, regions, skills, withName = true, withActive = false, busy, error, onCancel, onSubmit }) {
  const [name, setName] = useState(initial.name || "");
  const [region, setRegion] = useState(initial.region || "");
  const [chosen, setChosen] = useState(new Set(initial.skills || []));
  const [active, setActive] = useState(initial.is_active ?? true);
  const flip = (code) => { const next = new Set(chosen); if (next.has(code)) next.delete(code); else next.add(code); setChosen(next); };
  const send = (e) => {
    e.preventDefault();
    onSubmit({ ...(withName ? { name: name.trim() } : {}), region, skills: [...chosen], ...(withActive ? { is_active: active } : {}) });
  };
  return (
    <form className="mm-form" onSubmit={send}>
      <p className="ni-sub">{title}</p>
      <div className="mm-fields">
        {withName && <label className="mm-field"><span>Name <em>*</em></span><input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></label>}
        <label className="mm-field"><span>Region</span><select value={region} onChange={(e) => setRegion(e.target.value)}><option value="">Not stated</option>{regions.map((r) => <option key={r} value={r}>{r}</option>)}</select></label>
        {withActive && <label className="mm-field is-check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /><span>Active (can be assigned work)</span></label>}
        <div className="mm-field is-wide"><span>Equipment expertise</span>
          <span className="mm-pill-row">{skills.map((code) => <label key={code} className="mm-field is-check"><input type="checkbox" checked={chosen.has(code)} onChange={() => flip(code)} /><span>{words(code)}</span></label>)}</span>
        </div>
      </div>
      <ActionError error={error} />
      <div className="mm-actions">
        <button type="submit" className="button button-primary button-sm" disabled={busy || (withName && !name.trim())}>Save</button>
        <button type="button" className="button button-outline button-sm" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

export function TechnicianDetail({ technicianId, admin, nav, regions, skills, onClose, onChanged }) {
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState(false);
  const { data: t, error, loading } = useLoad(() => getTechnician(technicianId), [technicianId, version]);
  const action = useAction(() => { setEditing(false); setVersion((v) => v + 1); onChanged(); });
  return (
    <section className="card mm-detail" aria-label="Technician">
      <LoadState error={error} loading={loading}>
        {t && (
          <>
            <div className="ni-head">
              <h2>{t.name}</h2>{t.is_active ? <Badge tone="ok">Active</Badge> : <Badge tone="neutral">Inactive</Badge>}<Prov value={t.provenance} />
              <button type="button" className="link-button" onClick={onClose}>Close</button>
            </div>
            <p className="ni-note">
              {t.region || "Region not stated"} · {t.skills.length ? `expertise: ${t.skills.map(words).join(", ")}` : "expertise not recorded"}
              {t.authorisation_status ? ` · authorisation as recorded: ${words(t.authorisation_status.toLowerCase())}` : ""}
            </p>
            <div className="kpi-row">
              {[["Open", t.open], ["Awaiting approval", t.awaiting_approval], ["Returned for rework", t.rework], ["Approved", t.approved], ["Work orders", t.work_orders], ["Defects found", t.defects_found], ["Open corrective actions", t.actions_open]].map(([label, value]) => (
                <div key={label} className="kpi"><span>{label}</span><strong>{fmt(value)}</strong></div>
              ))}
            </div>
            <div className="mm-actions">
              <button type="button" className="button button-outline button-sm" onClick={() => nav.go("mworkorders", { technicianId: String(t.id) })}>All work orders of this technician</button>
              {admin && <button type="button" className="button button-outline button-sm" onClick={() => { action.clear(); setEditing(!editing); }}>Edit region, expertise or status</button>}
            </div>
            {editing && <TechnicianForm title="Edit technician" withName={false} withActive initial={t} regions={regions} skills={skills} busy={action.busy} error={action.error} onCancel={() => setEditing(false)}
              onSubmit={(body) => action.run(() => updateTechnician(t.id, body))} />}
            <div className="mm-section">
              <p className="ni-sub">Most recent work orders</p>
              <div className="table-scroll">
                <table className="results-table ni-table">
                  <thead><tr><th>Work order</th><th>Site</th><th>Equipment</th><th>Planned</th><th>Status</th></tr></thead>
                  <tbody>
                    {t.recent_work_orders.map((w) => (
                      <tr key={w.id} className="is-clickable" onClick={() => nav.openWorkOrder(w.id)}>
                        <td><span className="link-button">{w.reference}</span></td><td>{w.site.site_id} · {w.site.name}</td><td>{w.asset ? `${w.asset.equipment_type.name} ${w.asset.asset_ref}` : "Site level"}</td><td>{w.planned_date || "—"}</td><td><State value={w.state} /></td>
                      </tr>
                    ))}
                    {t.recent_work_orders.length === 0 && <tr><td colSpan={5} className="empty-row">No work order has been assigned.</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
            {t.assignments.length > 0 && (
              <div className="mm-section">
                <p className="ni-sub">Assignment history</p>
                <ul className="mm-history">
                  {t.assignments.map((a) => <li key={`${a.work_order_id}${a.at}`}><button type="button" className="link-button" onClick={() => nav.openWorkOrder(a.work_order_id)}>Work order {a.work_order_id}</button> {a.to === t.name ? `assigned${a.from ? ` from ${a.from}` : ""}` : `reassigned to ${a.to || "nobody"}`}<span className="mm-who"> · by {a.assigned_by} · {moment(a.at)}</span>{a.reason && <p>{a.reason}</p>}</li>)}
                </ul>
              </div>
            )}
            <History items={t.history} />
          </>
        )}
      </LoadState>
    </section>
  );
}
