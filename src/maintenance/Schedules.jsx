// Preventive Maintenance: the schedule, and the policies and frequency references it is planned from.
import React, { useEffect, useState } from "react";
import { Plus, Zap } from "lucide-react";
import {
  cancelSchedule, createSchedule, generateWorkOrders, getOptions, getPolicies, getSchedule, getSchedules, raiseWorkOrder, updatePolicy, updateSchedule,
  useActingUser
} from "./maintenanceApi.js";
import { LoadState, Pager, Select, SortTh, fmt, useLoad, words } from "../inventory/ui.jsx";
import { ActionError, AssetCell, CommonFilters, Composition, Form, History, Prov, SearchBox, SiteCell, State, Tabs, canAct, stateLabel, useAction } from "./mui.jsx";
import { SiteAssetPicker, useList } from "./lists.jsx";

const EMPTY = { region: "", equipmentType: "", recordType: "", state: "", due: "", dateFrom: "", dateTo: "", siteId: "", assetId: "" };

export default function Schedules({ nav, preset, onPresetUsed, action }) {
  const [tab, setTab] = useState("schedule");
  return (
    <div className="mm-stack">
      <Tabs label="Preventive maintenance" value={tab} onChange={setTab} tabs={[["schedule", "Schedule"], ["policies", "Policies and frequencies"]]} />
      {tab === "schedule" ? <ScheduleList nav={nav} preset={preset} onPresetUsed={onPresetUsed} opening={action} /> : <Policies />}
    </div>
  );
}

function ScheduleList({ nav, preset, onPresetUsed, opening }) {
  const user = useActingUser();
  const manager = canAct(user, "manager");
  const list = useList(EMPTY, "due_date", "asc", preset, onPresetUsed);
  const options = useLoad(() => getOptions(), []).data;
  const { data, error, loading } = useLoad(() => getSchedules(list.params), list.deps);
  const [panel, setPanel] = useState(null);
  useEffect(() => { if (opening === "create" && manager) setPanel("create"); }, [opening]);
  const [selected, setSelected] = useState(null);
  const [target, setTarget] = useState({ site: null, assetId: "" });
  const [generated, setGenerated] = useState(null);
  const action = useAction(() => { setPanel(null); list.reload(); });
  const head = (label, column) => <SortTh label={label} column={column} {...list.sorting} onSort={list.sortBy} />;
  const rows = data?.items || [];
  const technicians = (options?.technicians || []).filter((t) => t.is_active).map((t) => ({ value: t.id, label: t.name }));

  return (
    <>
      <section className="card">
        <div className="ni-toolbar">
          <SearchBox search={list.search} placeholder="Search by schedule, Site ID, site name or equipment" />
          {manager && <button type="button" className="button button-outline button-sm" onClick={() => { action.clear(); setPanel(panel === "generate" ? null : "generate"); }}><Zap size={13} /> Generate due work orders</button>}
          {manager && <button type="button" className="button button-primary button-sm" onClick={() => { action.clear(); setPanel(panel === "create" ? null : "create"); }}><Plus size={13} /> New schedule</button>}
        </div>
        {panel === "create" && (
          <div className="mm-form">
            <p className="ni-sub">New schedule</p>
            <SiteAssetPicker value={target} onChange={setTarget} assetRequired />
            <Form busy={action.busy} error={action.error} submit="Create schedule" onCancel={() => setPanel(null)} initial={{ maintenance_type: "PREVENTIVE_VISUAL" }}
              note="The frequency defaults to the one the policy or checklist of the equipment type states."
              fields={[{ name: "due_date", label: "Due date", type: "date", required: true },
                { name: "frequency", label: "Frequency", type: "select", options: options?.frequencies || [], placeholder: "As the policy states" },
                { name: "technician_id", label: "Planned technician", type: "select", numeric: true, options: technicians, placeholder: "Not planned" },
                { name: "maintenance_type", label: "Maintenance type" }, { name: "note", label: "Note", wide: true }]}
              onSubmit={(body) => target.site && target.assetId && action.run(() => createSchedule({ ...body, site_id: target.site.id, asset_id: Number(target.assetId) }))} />
          </div>
        )}
        {panel === "generate" && (
          <Form title="Raise work orders for due schedules" busy={action.busy} error={action.error} submit="Generate" onCancel={() => setPanel(null)} initial={{ horizon_days: 7, limit: 200 }}
            note="Only schedules whose equipment type has an approved maintenance policy are raised. Policies are approved under Policies and frequencies."
            fields={[{ name: "horizon_days", label: "Due within (days from the reference date)", type: "number", min: 0, max: 90, required: true }, { name: "limit", label: "Most work orders to raise", type: "number", min: 1, max: 1000, required: true }]}
            onSubmit={async (body) => { const result = await action.run(() => generateWorkOrders(body)); if (result) setGenerated(result); }} />
        )}
        {generated && (
          <div className="notice">
            <span><b>{fmt(generated.raised)} work orders raised</b>
              {fmt(generated.due_without_work_order)} planned schedules were due by {generated.until} without a work order; {fmt(generated.not_raised_no_approved_policy)} were not raised because their equipment type has no approved policy.</span>
            <button type="button" onClick={() => setGenerated(null)} aria-label="Dismiss">×</button>
          </div>
        )}
        <div className="ni-toolbar">
          <Select value={list.filters.due} onChange={list.set("due")} label="Timing">
            <option value="">Any timing</option><option value="overdue">Overdue</option><option value="due_today">Due on the reference date</option><option value="upcoming">Upcoming</option>
          </Select>
          <Select value={list.filters.state} onChange={list.set("state")} label="Status">
            <option value="">Any status</option>
            {(options?.states.schedule || []).map((s) => <option key={s} value={s}>{stateLabel(s)}</option>)}
          </Select>
          <CommonFilters options={options} filters={list.filters} set={list.set} />
          <label className="mm-field is-check"><span>Due from</span><input className="mm-input" type="date" value={list.filters.dateFrom} onChange={(e) => list.set("dateFrom")(e.target.value)} /></label>
          <label className="mm-field is-check"><span>to</span><input className="mm-input" type="date" value={list.filters.dateTo} onChange={(e) => list.set("dateTo")(e.target.value)} /></label>
          {list.filtered && <button type="button" className="link-button" onClick={list.clear}>Clear filters</button>}
        </div>
        <LoadState error={error} loading={loading}>
          {data && (
            <>
              <div className="table-scroll">
                <table className="results-table ni-table">
                  <thead><tr><th>Schedule</th>{head("Site", "site_id")}<th>Equipment</th>{head("Due date", "due_date")}<th>Frequency</th><th>Last completed</th>{head("Status", "state")}<th>Work order</th></tr></thead>
                  <tbody>
                    {rows.map((s) => (
                      <tr key={s.id} className={`is-clickable ${selected === s.id ? "is-selected" : ""}`} onClick={() => setSelected(s.id)}>
                        <td className="strong">{s.reference}</td>
                        <td><SiteCell site={s.site} onOpen={nav.openSite} /></td>
                        <td><AssetCell asset={s.asset} onOpen={nav.openAsset} /></td>
                        <td>{s.due_date || "—"}</td>
                        <td>{s.frequency ? words(s.frequency) : <span className="ni-missing">Not set</span>}</td>
                        <td>{s.last_completed_on || "—"}</td>
                        <td><span className="mm-meta"><State value={s.state} />{s.timing && s.timing !== "upcoming" && <State value={s.timing} />}</span></td>
                        <td>{s.work_order ? <button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); nav.openWorkOrder(s.work_order.id); }}>{s.work_order.reference}</button> : "—"}</td>
                        
                      </tr>
                    ))}
                    {rows.length === 0 && <tr><td colSpan={8} className="empty-row">No schedule matches the current search and filters.</td></tr>}
                  </tbody>
                </table>
              </div>
              <Pager data={data} total={data.total} noun="schedules" setPage={list.setPage} pageSize={list.pageSize} setPageSize={list.setPageSize} />
              <Composition value={data.composition} noun="schedules" />
            </>
          )}
        </LoadState>
      </section>
      {selected && <ScheduleDetail key={selected} scheduleId={selected} nav={nav} manager={manager} options={options} technicians={technicians} onClose={() => setSelected(null)} onChanged={list.reload} />}
    </>
  );
}

export function ScheduleDetail({ scheduleId, nav, manager, options, technicians, onClose, onChanged }) {
  const [version, setVersion] = useState(0);
  const [panel, setPanel] = useState(null);
  const { data: s, error, loading } = useLoad(() => getSchedule(scheduleId), [scheduleId, version]);
  const action = useAction((result) => { setPanel(null); setVersion((v) => v + 1); onChanged(); if (panel === "raise" && result?.id) nav.openWorkOrder(result.id); });
  const toggle = (name) => { action.clear(); setPanel(panel === name ? null : name); };
  return (
    <section className="card mm-detail" aria-label="Schedule">
      <LoadState error={error} loading={loading}>
        {s && (
          <>
            <div className="ni-head">
              <h2>Schedule {s.reference}</h2><State value={s.state} />{s.timing && <State value={s.timing} />}<Prov value={s.provenance} />
              <button type="button" className="link-button" onClick={onClose}>Close</button>
            </div>
            <p className="ni-note">
              {s.asset?.equipment_type.name} {s.asset?.asset_ref} at site {s.site.site_id} ({s.site.name || "unnamed"}) · due {s.due_date} · {s.frequency ? words(s.frequency) : "frequency not set"}
              {s.maintenance_type ? ` · ${words(s.maintenance_type.toLowerCase())}` : ""}{s.note ? ` · ${s.note}` : ""}
            </p>
            <div className="mm-actions">
              {s.work_order && <button type="button" className="button button-outline button-sm" onClick={() => nav.openWorkOrder(s.work_order.id)}>Open work order {s.work_order.reference}</button>}
              {manager && s.state === "planned" && <button type="button" className="button button-primary button-sm" onClick={() => toggle("raise")}>Raise work order</button>}
              {manager && s.state === "planned" && <button type="button" className="button button-outline button-sm" onClick={() => toggle("edit")}>Change</button>}
              {manager && s.state === "planned" && <button type="button" className="button button-outline button-sm" onClick={() => toggle("cancel")}>Cancel schedule</button>}
              {!manager && s.state === "planned" && <span className="ni-note">A manager raises, changes or cancels a schedule.</span>}
            </div>
            {!panel && <ActionError error={action.error} onClose={action.clear} />}
            {panel === "raise" && <Form title="Raise the work order" busy={action.busy} error={action.error} submit="Raise work order" onCancel={() => setPanel(null)}
              fields={[{ name: "technician_id", label: "Assign to", type: "select", numeric: true, options: technicians, placeholder: "Assign later" }, { name: "priority", label: "Priority", type: "select", options: options?.priorities || [], placeholder: "From the due date" }]}
              onSubmit={(body) => action.run(() => raiseWorkOrder(s.id, body))} />}
            {panel === "edit" && <Form title="Change the schedule" busy={action.busy} error={action.error} onCancel={() => setPanel(null)} initial={{ due_date: s.due_date || "", frequency: s.frequency || "" }}
              fields={[{ name: "due_date", label: "Due date", type: "date" }, { name: "frequency", label: "Frequency", type: "select", options: options?.frequencies || [], placeholder: "Unchanged" },
                { name: "technician_id", label: "Planned technician", type: "select", numeric: true, options: technicians, placeholder: "Unchanged" }, { name: "reason", label: "Reason for the change", required: true, wide: true }]}
              onSubmit={(body) => action.run(() => updateSchedule(s.id, body))} />}
            {panel === "cancel" && <Form title="Cancel the schedule" busy={action.busy} error={action.error} submit="Cancel schedule" onCancel={() => setPanel(null)}
              fields={[{ name: "reason", label: "Reason", required: true, wide: true }]} onSubmit={(body) => action.run(() => cancelSchedule(s.id, body))} />}
            <History items={s.history} />
          </>
        )}
      </LoadState>
    </section>
  );
}

export function Policies() {
  const user = useActingUser();
  const manager = canAct(user, "manager");
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState(null);
  const { data, error, loading } = useLoad(() => getPolicies(), [version]);
  const options = useLoad(() => getOptions(), []).data;
  const action = useAction(() => { setEditing(null); setVersion((v) => v + 1); });
  return (
    <LoadState error={error} loading={loading}>
      {data && (
        <>
          <section className="card">
            <div className="card-head"><div><h2>Maintenance policies</h2><p>{data.note}</p></div></div>
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead><tr><th>Policy</th><th>Equipment</th><th>Routine frequency as written</th><th>Scheduling frequency</th><th>Lead time</th><th>Criticality</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {data.items.map((p) => (
                    <tr key={p.id}>
                      <td className="strong">{p.reference}</td><td>{p.equipment_name}</td><td className="wrap">{p.routine_frequency || "—"}</td>
                      <td>{p.frequency ? words(p.frequency) : "—"}{p.frequency && !p.frequency_is_set && <small className="mm-table-note"> (read from the text)</small>}</td>
                      <td>{p.lead_days === null ? "—" : `${p.lead_days} days`}</td><td>{p.criticality || "—"}</td><td><State value={p.state} /></td>
                      <td>{manager && <button type="button" className="link-button" onClick={() => { action.clear(); setEditing(p); }}>Review</button>}</td>
                    </tr>
                  ))}
                  {data.items.length === 0 && <tr><td colSpan={8} className="empty-row">No maintenance policy is recorded.</td></tr>}
                </tbody>
              </table>
            </div>
            {editing && (
              <Form key={editing.id} title={`Policy ${editing.reference} · ${editing.equipment_name}`} busy={action.busy} error={action.error} onCancel={() => setEditing(null)}
                initial={{ state: editing.state, frequency: editing.frequency || "", lead_days: editing.lead_days ?? "" }}
                note="Work orders are generated automatically only under an approved policy. The decision is recorded in the audit history."
                fields={[{ name: "state", label: "Status", type: "select", required: true, options: options?.states.policy || ["draft", "approved", "retired"] },
                  { name: "frequency", label: "Scheduling frequency", type: "select", options: options?.frequencies || [], placeholder: "Not set" },
                  { name: "lead_days", label: "Raise work orders this many days ahead", type: "number", min: 0, max: 90 }, { name: "comment", label: "Comment", wide: true }]}
                onSubmit={(body) => action.run(() => updatePolicy(editing.id, body))} />
            )}
          </section>
          <section className="card">
            <div className="card-head"><div><h2>Frequency references</h2><p>Published reference intervals by equipment. Reference content: not a record of maintenance performed.</p></div></div>
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead><tr><th>Equipment</th><th>Reference interval</th><th>Baseline</th><th>Basis</th><th>References</th></tr></thead>
                <tbody>
                  {data.frequency_references.map((f) => <tr key={f.id}><td className="strong">{f.equipment}</td><td className="wrap">{f.reference_interval || "—"}</td><td className="wrap">{f.baseline || "—"}</td><td className="wrap">{f.basis || "—"}</td><td>{f.reference_ids || "—"}</td></tr>)}
                  {data.frequency_references.length === 0 && <tr><td colSpan={5} className="empty-row">No frequency reference is recorded.</td></tr>}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </LoadState>
  );
}
