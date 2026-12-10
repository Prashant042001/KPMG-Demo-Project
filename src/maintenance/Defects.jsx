// Defects: the register and one defect with its corrective actions, closure evidence and history.
import React, { useState } from "react";
import { ArrowLeft, TriangleAlert } from "lucide-react";
import { createAction, getDefect, getDefects, getOptions, openEvidence, updateAction, updateDefect, uploadEvidence, useActingUser, verifyAction } from "./maintenanceApi.js";
import { Badge, FieldRows, LoadState, Pager, Select, SortTh, useLoad } from "../inventory/ui.jsx";
import { ActionError, AssetCell, CommonFilters, Composition, Disclosure, Files, Form, History, Prov, SearchBox, Severity, SiteCell, State, canAct, moment, stateLabel, useAction } from "./mui.jsx";
import { useList } from "./lists.jsx";

const EMPTY = { region: "", equipmentType: "", recordType: "", state: "", severity: "", escalated: "", siteId: "", assetId: "" };

export default function Defects({ nav, preset, onPresetUsed, defectId, onSelect }) {
  const list = useList(EMPTY, "id", "desc", preset, onPresetUsed);
  const options = useLoad(() => getOptions(), []).data;
  const { data, error, loading } = useLoad(() => getDefects(list.params), list.deps);
  const head = (label, column) => <SortTh label={label} column={column} {...list.sorting} onSort={list.sortBy} />;
  if (defectId) return <DefectDetail defectId={defectId} nav={nav} options={options} onBack={() => { onSelect(null); list.reload(); }} />;
  const rows = data?.items || [];
  return (
    <section className="card">
      <div className="ni-toolbar"><SearchBox search={list.search} placeholder="Search by defect, description, Site ID or equipment" /></div>
      <div className="ni-toolbar">
        <Select value={list.filters.state} onChange={list.set("state")} label="Status">
          <option value="">Any status</option>
          {(options?.states.defect || []).map((s) => <option key={s} value={s}>{stateLabel(s)}</option>)}
        </Select>
        <Select value={list.filters.severity} onChange={list.set("severity")} label="Severity">
          <option value="">Any severity</option>
          {(options?.severities || []).map((s) => <option key={s} value={s}>{s}</option>)}
        </Select>
        <Select value={list.filters.escalated} onChange={list.set("escalated")} label="Escalation">
          <option value="">Escalated or not</option><option value="true">Escalated</option><option value="false">Not escalated</option>
        </Select>
        <CommonFilters options={options} filters={list.filters} set={list.set} />
        {list.filtered && <button type="button" className="link-button" onClick={list.clear}>Clear filters</button>}
      </div>
      <LoadState error={error} loading={loading}>
        {data && (
          <>
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead><tr>{head("Defect", "id")}{head("Severity", "severity")}<th>Description</th>{head("Site", "site_id")}<th>Equipment</th>{head("Target date", "target_date")}<th>Corrective actions</th><th>Status</th></tr></thead>
                <tbody>
                  {rows.map((d) => (
                    <tr key={d.id} className="is-clickable" onClick={() => onSelect(d.id)}>
                      <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); onSelect(d.id); }}>{d.reference}</button></td>
                      <td><Severity value={d.severity} /></td>
                      <td className="wrap">{d.description || "—"}</td>
                      <td><SiteCell site={d.site} onOpen={nav.openSite} /></td>
                      <td><AssetCell asset={d.asset} onOpen={nav.openAsset} /></td>
                      <td>{d.target_date || "—"}</td>
                      <td>{d.actions.total ? `${d.actions.open} open of ${d.actions.total}` : "None"}</td>
                      <td><span className="mm-meta"><State value={d.state} />{d.escalated && <Badge tone="bad">Escalated</Badge>}</span></td>
                      
                    </tr>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={8} className="empty-row">No defect matches the current search and filters.</td></tr>}
                </tbody>
              </table>
            </div>
            <Pager data={data} total={data.total} noun="defects" setPage={list.setPage} pageSize={list.pageSize} setPageSize={list.setPageSize} />
            <Composition value={data.composition} noun="defects" />
          </>
        )}
      </LoadState>
    </section>
  );
}

export function DefectDetail({ defectId, nav, options, onBack }) {
  const user = useActingUser();
  const [version, setVersion] = useState(0);
  const [panel, setPanel] = useState(null);
  const { data: d, error, loading } = useLoad(() => getDefect(defectId), [defectId, version]);
  const action = useAction(() => { setPanel(null); setVersion((v) => v + 1); });
  const toggle = (name) => { action.clear(); setPanel(panel === name ? null : name); };
  const manager = canAct(user, "manager");
  const worker = canAct(user, "manager", "technician");
  const technicians = (options?.technicians || []).filter((t) => t.is_active).map((t) => ({ value: t.id, label: t.name }));
  return (
    <section className="card mm-detail" aria-label="Defect">
      <button type="button" className="link-button ni-back" onClick={onBack}><ArrowLeft size={13} /> Back to the defects</button>
      <LoadState error={error} loading={loading}>
        {d && (
          <>
            <div className="ni-head"><h2><TriangleAlert size={16} /> Defect {d.reference}</h2><Severity value={d.severity} /><State value={d.state} />{d.escalated && <Badge tone="bad">Escalated</Badge>}<Prov value={d.provenance} /></div>
            <div className="ni-split">
              <FieldRows note="Not recorded" rows={[
                ["Description", d.description],
                ["Recommended action", d.recommended_action],
                ["Failed check", d.result?.parameter, d.result && `${d.result.parameter}${d.result.comments ? ` · ${d.result.comments}` : ""}`],
                ["Work order", d.work_order?.reference, d.work_order && <button type="button" className="link-button" onClick={() => nav.openWorkOrder(d.work_order.id)}>{d.work_order.reference}</button>],
                ["Site", d.site.site_id, <button type="button" className="link-button" onClick={() => nav.openSite(d.site.id)}>{d.site.site_id} · {d.site.name || "Unnamed site"}</button>],
                ["Equipment", d.asset?.asset_ref, d.asset && <button type="button" className="link-button" onClick={() => nav.openAsset(d.asset.id)}>{d.asset.equipment_type.name} · {d.asset.asset_ref}</button>]
              ]} />
              <FieldRows note="Not recorded" rows={[
                ["Identified", d.identified_on], ["Owner", d.owner?.name], ["Target resolution date", d.target_date],
                ["Closed", moment(d.closed_at)], ["Closure note", d.closure_note],
                ["Status in the imported dataset", d.status_as_recorded !== d.state ? d.status_as_recorded : null]
              ]} />
            </div>
            <div className="mm-actions">
              {worker && d.state !== "closed" && <button type="button" className="button button-primary button-sm" onClick={() => toggle("action")}>Add corrective action</button>}
              {manager && <button type="button" className="button button-outline button-sm" onClick={() => toggle("update")}>Update defect</button>}
              {worker && <button type="button" className="button button-outline button-sm" onClick={() => toggle("upload")}>Upload closure evidence</button>}
              {!user && <span className="ni-note">Choose who is acting (top of the page) to work on this defect.</span>}
            </div>
            {!panel && <ActionError error={action.error} onClose={action.clear} />}
            {panel === "action" && <Form title="Corrective action" busy={action.busy} error={action.error} submit="Add corrective action" onCancel={() => setPanel(null)}
              fields={[{ name: "description", label: "Action to take", required: true, wide: true }, { name: "technician_id", label: "Responsible technician", type: "select", numeric: true, options: technicians, placeholder: "Defect owner" }, { name: "target_date", label: "Target date", type: "date" }]}
              onSubmit={(body) => action.run(() => createAction({ ...body, defect_id: d.id }))} />}
            {panel === "update" && <Form title="Update the defect" busy={action.busy} error={action.error} onCancel={() => setPanel(null)}
              initial={{ state: d.state, severity: d.severity || "", target_date: d.target_date || "", escalated: d.escalated }}
              note="Closing a defect needs a closure note. The earlier values stay in the history."
              fields={[{ name: "state", label: "Status", type: "select", required: true, options: options?.states.defect || [] }, { name: "severity", label: "Severity", type: "select", options: options?.severities || [], placeholder: "Unchanged" },
                { name: "owner_technician_id", label: "Owner", type: "select", numeric: true, options: technicians, placeholder: "Unchanged" }, { name: "target_date", label: "Target resolution date", type: "date" },
                { name: "escalated", label: "Escalated to management", type: "checkbox" }, { name: "closure_note", label: "Closure note", type: "textarea" }, { name: "comment", label: "Comment", wide: true }]}
              onSubmit={(body) => action.run(() => updateDefect(d.id, body))} />}
            {panel === "upload" && <Form title="Upload evidence for this defect" busy={action.busy} error={action.error} submit="Upload" onCancel={() => setPanel(null)} note="JPEG, PNG, WebP or PDF."
              fields={[{ name: "file", label: "File", type: "file", accept: ".jpg,.jpeg,.png,.webp,.pdf", required: true }, { name: "note", label: "Note", wide: true }]}
              onSubmit={(body) => action.run(() => uploadEvidence({ entityType: "defect", entityId: d.id, category: "defect", file: body.file, note: body.note || "" }))} />}

            <div className="mm-section">
              <div className="mm-section-head"><h3>Corrective actions</h3></div>
              {d.actions.length === 0 && <p className="ni-note">No corrective action has been recorded.</p>}
              {d.actions.map((a) => <ActionRow key={a.id} a={a} user={user} onChanged={() => setVersion((v) => v + 1)} />)}
            </div>
            <div className="mm-section">
              <div className="mm-section-head"><h3>Evidence</h3></div>
              <Files files={d.files} onOpen={(id) => action.run(() => openEvidence(id))} />
            </div>
            <div className="mm-section"><History items={d.history} /></div>
          </>
        )}
      </LoadState>
    </section>
  );
}

// One corrective action with the steps open to the acting user: progress, completion, then a manager's verification.
export function ActionRow({ a, user, onChanged, context }) {
  const [panel, setPanel] = useState(null);
  const action = useAction(() => { setPanel(null); onChanged(); });
  const toggle = (name) => { action.clear(); setPanel(panel === name ? null : name); };
  const worker = canAct(user, "manager", "technician");
  return (
    <div className="mm-form">
      <div className="mm-meta">
        <b>{a.reference}</b><State value={a.state} /><Prov value={a.provenance} />{a.is_overdue && <Badge tone="bad">Past the target date</Badge>}
        <span>{a.description || "Corrective action as recorded in the dataset"}</span>
      </div>
      {context}
      <span className="mm-table-note">
        {a.technician?.name || "Unassigned"} · target {a.target_date || "not set"}{a.completed_at ? ` · completed ${moment(a.completed_at)}` : ""}{a.verified_by ? ` · verified by ${a.verified_by} ${moment(a.verified_at)}` : ""}
        {a.progress_note ? ` · ${a.progress_note}` : ""}
      </span>
      <div className="mm-actions">
        {worker && ["pending", "in_progress"].includes(a.state) && <button type="button" className="link-button" onClick={() => toggle("progress")}>Record progress or completion</button>}
        {canAct(user, "manager") && a.state === "completed" && <button type="button" className="link-button" onClick={() => toggle("verify")}>Verify</button>}
        {worker && <button type="button" className="link-button" onClick={() => toggle("upload")}>Upload completion evidence</button>}
      </div>
      {!panel && <ActionError error={action.error} onClose={action.clear} />}
      {panel === "progress" && <Form busy={action.busy} error={action.error} onCancel={() => setPanel(null)} initial={{ state: a.state === "pending" ? "in_progress" : "completed" }}
        fields={[{ name: "state", label: "Status", type: "select", required: true, options: ["in_progress", "completed"] }, { name: "target_date", label: "Target date", type: "date" }, { name: "progress_note", label: "What was done (required to complete)", type: "textarea" }]}
        onSubmit={(body) => action.run(() => updateAction(a.id, body))} />}
      {panel === "verify" && <Form busy={action.busy} error={action.error} submit="Record verification" onCancel={() => setPanel(null)} initial={{ accepted: true }}
        note="Unticked, the action goes back to in progress."
        fields={[{ name: "accepted", label: "The completed work is accepted", type: "checkbox" }, { name: "comment", label: "Comment", wide: true }]}
        onSubmit={(body) => action.run(() => verifyAction(a.id, body))} />}
      {panel === "upload" && <Form busy={action.busy} error={action.error} submit="Upload" onCancel={() => setPanel(null)} note="JPEG, PNG, WebP or PDF."
        fields={[{ name: "file", label: "File", type: "file", accept: ".jpg,.jpeg,.png,.webp,.pdf", required: true }, { name: "note", label: "Note", wide: true }]}
        onSubmit={(body) => action.run(() => uploadEvidence({ entityType: "corrective_action", entityId: a.id, category: "corrective_action", file: body.file, note: body.note || "" }))} />}
    </div>
  );
}
