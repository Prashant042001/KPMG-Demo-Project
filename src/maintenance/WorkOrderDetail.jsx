// One work order from start to finish: assignment, checklist, inspection results, defects, corrective actions,
// evidence, manager decision and history. The buttons shown are the actions the backend allows the acting user now.
import React, { useEffect, useState } from "react";
import { ArrowLeft, CheckCircle2, ClipboardCheck, FileText, Paperclip, ShieldCheck, TriangleAlert, Wrench } from "lucide-react";
import {
  assignWorkOrder, cancelWorkOrder, createAction, createDefect, decideWorkOrder, getOptions, getWorkOrder, openEvidence, saveInspection,
  startWorkOrder, submitWorkOrder, uploadEvidence, useActingUser
} from "./maintenanceApi.js";
import { Badge, FieldRows, LoadState, useLoad, words } from "../inventory/ui.jsx";
import { ActionError, Disclosure, Files, Form, History, Prov, Severity, State, day, moment, stateLabel, useAction } from "./mui.jsx";

const STEPS = ["open", "assigned", "in_progress", "pending_approval", "approved"];
const EVIDENCE_TYPES = ".jpg,.jpeg,.png,.webp,.pdf";

function Steps({ state }) {
  const stopped = ["rejected", "cancelled", "rework"].includes(state);
  const at = STEPS.indexOf(stopped ? (state === "rework" ? "in_progress" : "pending_approval") : state);
  return (
    <div className="mm-steps" aria-label="Progress of the work order">
      {STEPS.map((step, i) => <span key={step} className={!stopped && i === at ? "is-now" : i < at || state === "approved" ? "is-done" : ""}>{stateLabel(step)}</span>)}
      {stopped && <span className="is-stop">{stateLabel(state)}</span>}
    </div>
  );
}

export default function WorkOrderDetail({ orderId, nav, onBack }) {
  const user = useActingUser();
  const [version, setVersion] = useState(0);
  const [panel, setPanel] = useState(null);
  const { data: order, error, loading } = useLoad(() => getWorkOrder(orderId), [orderId, version, user?.id]);
  const options = useLoad(() => getOptions(), []).data;
  const action = useAction(() => { setPanel(null); setVersion((v) => v + 1); });
  const can = (name) => Boolean(order?.allowed_actions.includes(name));
  const toggle = (name) => { action.clear(); setPanel(panel === name ? null : name); };
  const technicians = (options?.technicians || []).filter((t) => t.is_active).map((t) => ({ value: t.id, label: `${t.name}${t.region ? ` · ${t.region}` : ""}` }));

  return (
    <section className="card mm-detail" aria-label="Work order">
      <button type="button" className="link-button ni-back" onClick={onBack}><ArrowLeft size={13} /> Back to the list</button>
      <LoadState error={error} loading={loading}>
        {order && (
          <>
            <div className="ni-head">
              <h2><Wrench size={16} /> Work order {order.reference}</h2>
              <State value={order.state} />{order.priority && <Badge tone="neutral">Priority {order.priority}</Badge>}
            </div>
            <Steps state={order.state} />

            <div className="ni-split">
              <FieldRows note="Not recorded" rows={[
                ["Site", order.site.site_id, <button type="button" className="link-button" onClick={() => nav.openSite(order.site.id)}>{order.site.site_id} · {order.site.name || "Unnamed site"}</button>],
                ["Region", order.site.region],
                ["Equipment", order.asset?.asset_ref, order.asset && <button type="button" className="link-button" onClick={() => nav.openAsset(order.asset.id)}>{order.asset.equipment_type.name} · {order.asset.asset_ref}</button>],
                ["Record source", order.provenance, <Prov value={order.provenance} />],
                ["Work type", order.work_type && words(order.work_type.toLowerCase())],
                ["Description", order.description],
                ["Schedule", order.schedule?.reference, order.schedule && `${order.schedule.reference} · due ${order.schedule.due_date}`]
              ]} />
              <FieldRows note="Not recorded" rows={[
                ["Assigned technician", order.technician?.name],
                ["Planned date", order.planned_date],
                ["Due date", order.due_date],
                ["Started", moment(order.started_at)],
                ["Completed", moment(order.completed_at)],
                ["Raised by", order.created_by],
                ["Remarks", order.remarks],
                ["Status in the imported dataset", order.status_as_recorded !== order.state ? order.status_as_recorded : null]
              ]} />
            </div>

            <div className="mm-actions">
              {can("assign") && <button type="button" className="button button-outline button-sm" onClick={() => toggle("assign")}>{order.technician ? "Reassign" : "Assign technician"}</button>}
              {can("start") && <button type="button" className="button button-primary button-sm" disabled={action.busy} onClick={() => action.run(() => startWorkOrder(order.id))}>{order.state === "rework" ? "Resume work" : "Start work"}</button>}
              {can("submit") && <button type="button" className="button button-primary button-sm" disabled={action.busy} onClick={() => action.run(() => submitWorkOrder(order.id))}>Submit for manager approval</button>}
              {can("decide") && <button type="button" className="button button-primary button-sm" onClick={() => toggle("decide")}>Record decision</button>}
              {can("cancel") && <button type="button" className="button button-outline button-sm" onClick={() => toggle("cancel")}>Cancel work order</button>}
              {order.allowed_actions.length === 0 && <span className="ni-note">{user ? "No action is open to the acting user in this state." : "Choose who is acting (top of the page) to work on this order."}</span>}
            </div>
            {!panel && <ActionError error={action.error} onClose={action.clear} />}
            {panel === "assign" && (
              <Form title={order.technician ? `Reassign from ${order.technician.name}` : "Assign a technician"} busy={action.busy} error={action.error} submit="Assign" onCancel={() => setPanel(null)}
                fields={[{ name: "technician_id", label: "Technician", type: "select", numeric: true, required: true, options: technicians, placeholder: "Choose a technician" },
                  { name: "reason", label: order.technician ? "Reason for the reassignment" : "Note", required: Boolean(order.technician), wide: true }]}
                onSubmit={(body) => action.run(() => assignWorkOrder(order.id, body))} />
            )}
            {panel === "cancel" && (
              <Form title="Cancel this work order" busy={action.busy} error={action.error} submit="Cancel work order" onCancel={() => setPanel(null)}
                fields={[{ name: "reason", label: "Reason", required: true, wide: true }]} note="A cancelled work order is kept with its history. A schedule it was raised from becomes planned again."
                onSubmit={(body) => action.run(() => cancelWorkOrder(order.id, body))} />
            )}
            {panel === "decide" && (
              <Form title="Manager decision" busy={action.busy} error={action.error} submit="Record decision" onCancel={() => setPanel(null)}
                fields={[{ name: "decision", label: "Decision", type: "select", required: true, placeholder: "Choose", options: [{ value: "approved", label: "Approve" }, { value: "returned", label: "Return for rework" }, { value: "rejected", label: "Reject" }] },
                  { name: "rejection_reason", label: "Reason (required to return or reject)", wide: true }, { name: "comments", label: "Comments", type: "textarea" }]}
                onSubmit={(body) => action.run(() => decideWorkOrder(order.id, body))} />
            )}

            <Inspection order={order} editable={can("save_inspection")} canRaise={can("raise_defect")} options={options} onChanged={() => setVersion((v) => v + 1)} />

            <div className="mm-section">
              <div className="mm-section-head"><h3><TriangleAlert size={14} /> Defects and corrective actions</h3></div>
              {order.defects.length === 0 && <p className="ni-note">No defect has been raised on this work order.</p>}
              {order.defects.map((d) => (
                <div key={d.id} className="mm-form">
                  <div className="mm-meta">
                    <button type="button" className="link-button" onClick={() => nav.openDefect(d.id)}>{d.reference}</button>
                    <Severity value={d.severity} /><State value={d.state} />{d.escalated && <Badge tone="bad">Escalated</Badge>}
                    <span>{d.description}</span>
                  </div>
                  {d.actions.map((a) => (
                    <div key={a.id} className="mm-meta mm-table-note">
                      <CheckCircle2 size={13} /> {a.reference} · {a.description || "Corrective action as recorded in the dataset"} · {a.technician?.name || "unassigned"} · target {a.target_date || "not set"} <State value={a.state} />
                    </div>
                  ))}
                  {d.actions.length === 0 && <span className="mm-table-note">No corrective action yet.</span>}
                  {can("raise_defect") && !["closed"].includes(d.state) && (
                    panel === `action${d.id}`
                      ? <Form title="Corrective action" busy={action.busy} error={action.error} submit="Add corrective action" onCancel={() => setPanel(null)}
                        fields={[{ name: "description", label: "Action to take", required: true, wide: true }, { name: "technician_id", label: "Responsible technician", type: "select", numeric: true, options: technicians, placeholder: "Assigned technician" }, { name: "target_date", label: "Target date", type: "date" }]}
                        onSubmit={(body) => action.run(() => createAction({ ...body, defect_id: d.id }))} />
                      : <button type="button" className="link-button" onClick={() => toggle(`action${d.id}`)}>Add corrective action</button>
                  )}
                </div>
              ))}
            </div>

            <div className="mm-section">
              <div className="mm-section-head"><h3><Paperclip size={14} /> Evidence</h3>
                {can("upload_evidence") && <button type="button" className="link-button" onClick={() => toggle("upload")}>Upload a file</button>}</div>
              <Files files={order.evidence.files} placeholders={order.evidence.placeholders} onOpen={(id) => action.run(() => openEvidence(id))} />
              {panel === "upload" && (
                <Form title="Upload evidence" busy={action.busy} error={action.error} submit="Upload" onCancel={() => setPanel(null)}
                  initial={{ category: "inspection" }} note={`JPEG, PNG, WebP or PDF. The file is checked by the backend before it is stored.`}
                  fields={[{ name: "file", label: "File", type: "file", accept: EVIDENCE_TYPES, required: true },
                    { name: "category", label: "Kind of evidence", type: "select", required: true, options: (options?.evidence_categories || ["inspection", "completion"]) },
                    { name: "note", label: "Note", wide: true }]}
                  onSubmit={(body) => action.run(() => uploadEvidence({ entityType: "work_order", entityId: order.id, category: body.category, file: body.file, note: body.note || "" }))} />
              )}
            </div>

            <div className="mm-section">
              <div className="mm-section-head"><h3><ShieldCheck size={14} /> Manager approval</h3></div>
              {order.approvals.length === 0
                ? <p className="ni-note">Not submitted for approval. An inspection or a report does not make a work order approved; only a manager's decision does.</p>
                : (
                  <ul className="mm-history">
                    {order.approvals.map((a) => (
                      <li key={a.id}>
                        <State value={a.decision} /> <span className="mm-who">{a.submitted_by ? `submitted by ${a.submitted_by} ${moment(a.submitted_at) || ""} · ` : ""}{a.decision === "pending" ? `awaiting ${a.manager?.name || "a manager"}` : `${a.manager?.name || "manager"} · ${moment(a.decided_at) || ""}`}</span>
                        {a.rejection_reason && <p>Reason: {a.rejection_reason}</p>}
                        {a.comments && <p>{a.comments}</p>}
                      </li>
                    ))}
                  </ul>
                )}
            </div>

            {order.report && (
              <div className="mm-section">
                <div className="mm-section-head"><h3><FileText size={14} /> Maintenance report</h3><span className="mm-meta"><State value={order.report.state} /><Prov value={order.report.provenance} /></span></div>
                <p className="ni-note">{order.report.reference} · generated {order.report.generated_on || "—"}</p>
                {order.report.summary && <p>{order.report.summary}</p>}
              </div>
            )}

            <div className="mm-section">
              {order.assignments.length > 0 && (
                <div>
                  <p className="ni-sub">Assignment history</p>
                  <ul className="mm-history">
                    {order.assignments.map((a) => <li key={a.at + (a.technician?.id || "")}><b>{a.technician?.name || "Unassigned"}</b>{a.previous ? ` (from ${a.previous.name})` : ""}<span className="mm-who"> · by {a.assigned_by} · {moment(a.at)}</span>{a.reason && <p>{a.reason}</p>}</li>)}
                  </ul>
                </div>
              )}
              <History items={order.history} />
            </div>
          </>
        )}
      </LoadState>
    </section>
  );
}

// The checklist of the equipment and the results recorded against it. Editable while the technician is working.
function Inspection({ order, editable, canRaise, options, onChanged }) {
  const run = order.inspection;
  const items = (order.checklist?.items || []).filter((i) => i.is_active);
  const recorded = Object.fromEntries((run?.results || []).filter((r) => r.checklist_item_id).map((r) => [r.checklist_item_id, r]));
  const [draft, setDraft] = useState({});
  const [comments, setComments] = useState("");
  const [raising, setRaising] = useState(null);
  const action = useAction(() => { setRaising(null); onChanged(); });
  useEffect(() => {
    setDraft(Object.fromEntries(items.map((i) => [i.id, { result: recorded[i.id]?.result || "", measured_value: recorded[i.id]?.measured_value || "", comments: recorded[i.id]?.comments || "" }])));
    setComments(run?.comments || "");
  }, [order.id, run?.id, run?.results.length, editable]);
  const set = (id, key, value) => setDraft((d) => ({ ...d, [id]: { ...d[id], [key]: value } }));
  const save = () => action.run(() => saveInspection(order.id, {
    comments,
    results: items.filter((i) => draft[i.id]?.result).map((i) => ({ checklist_item_id: i.id, result: draft[i.id].result, measured_value: draft[i.id].measured_value || "", comments: draft[i.id].comments || "" }))
  }));
  const withDefect = new Set(order.defects.map((d) => d.result_id).filter(Boolean));
  const itemOf = Object.fromEntries(items.map((i) => [i.id, i]));
  const done = items.filter((i) => draft[i.id]?.result).length;

  return (
    <div className="mm-section">
      <div className="mm-section-head">
        <h3><ClipboardCheck size={14} /> Inspection checklist</h3>
        <span className="mm-meta">{run && <State value={run.state} />}{order.checklist && <span className="mm-table-note">{order.checklist.equipment_name} · {order.checklist.reference || `checklist ${order.checklist.id}`} · version {order.checklist.version}</span>}</span>
      </div>
      {!order.checklist && <p className="ni-note">No checklist is defined for this equipment type. An administrator can add one in the Checklist Library.</p>}
      {run && <p className="ni-note">{run.reference} · {run.technician?.name || "no technician recorded"} · started {moment(run.started_at) || "—"} · completed {moment(run.completed_at) || "—"}{run.comments ? ` · ${run.comments}` : ""}</p>}

      {editable && order.checklist ? (
        <>
          <div className="table-scroll">
            <table className="results-table ni-table mm-check">
              <thead><tr><th>#</th><th>Check</th><th>Acceptance</th><th>Result</th><th>Measurement</th><th>Observation</th></tr></thead>
              <tbody>
                {items.map((i) => (
                  <tr key={i.id}>
                    <td>{i.position}</td>
                    <td className="mm-param"><b>{i.parameter}</b>{!i.is_mandatory && <em> (optional)</em>}<small>{[i.method, i.instructions, i.safety_note && `Safety: ${i.safety_note}`].filter(Boolean).join(" · ")}</small></td>
                    <td className="mm-param">{i.acceptance_criteria || "—"}{i.risk_severity && <small>Risk if failed: {i.risk_severity}</small>}</td>
                    <td>
                      <span className="mm-result" role="group" aria-label={`Result for ${i.parameter}`}>
                        {(options?.results || ["PASS", "FAIL", "NA"]).map((r) => <button key={r} type="button" className={draft[i.id]?.result === r ? `is-${r}` : ""} onClick={() => set(i.id, "result", r)}>{r === "NA" ? "N/A" : words(r.toLowerCase())}</button>)}
                      </span>
                    </td>
                    <td>{i.response_type === "measurement" ? <input className="mm-input" value={draft[i.id]?.measured_value || ""} maxLength={120} placeholder={i.unit ? `Value in ${i.unit}` : "Value"} onChange={(e) => set(i.id, "measured_value", e.target.value)} /> : "—"}</td>
                    <td><input className="mm-input" value={draft[i.id]?.comments || ""} maxLength={500} placeholder={draft[i.id]?.result === "FAIL" ? "Required for a failed check" : "Optional"} onChange={(e) => set(i.id, "comments", e.target.value)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <label className="mm-field"><span>Inspection comments</span><textarea rows={2} value={comments} maxLength={2000} onChange={(e) => setComments(e.target.value)} /></label>
          <ActionError error={action.error} onClose={action.clear} />
          <div className="mm-actions">
            <button type="button" className="button button-primary button-sm" disabled={action.busy} onClick={save}>Save results</button>
            <span className="ni-note">{done} of {items.length} checks answered. Save, then submit for manager approval above.</span>
          </div>
        </>
      ) : run && run.results.length > 0 ? (
        <div className="table-scroll">
          <table className="results-table ni-table mm-check">
            <thead><tr><th>Check</th><th>Result</th><th>Measurement</th><th>Observation</th><th>Defect</th></tr></thead>
            <tbody>
              {run.results.map((r) => (
                <tr key={r.id}>
                  <td className="mm-param"><b>{r.parameter || itemOf[r.checklist_item_id]?.parameter}</b></td>
                  <td>{r.result === "FAIL" ? <Badge tone="bad">Fail</Badge> : r.result === "PASS" ? <Badge tone="ok">Pass</Badge> : <Badge tone="neutral">{r.result === "NA" ? "N/A" : r.result}</Badge>}</td>
                  <td>{r.measured_value || "—"}</td>
                  <td className="mm-param">{r.comments || "—"}</td>
                  <td>{r.result !== "FAIL" ? "—" : withDefect.has(r.id) ? "Raised" : canRaise ? <button type="button" className="link-button" onClick={() => { action.clear(); setRaising(r.id); }}>Raise defect</button> : "Not raised"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : order.checklist ? (
        <>
          <p className="ni-note">No result has been recorded. The checklist below is what the technician will complete once the work is started.</p>
          <ol className="ni-list">{items.map((i) => <li key={i.id}><b>{i.parameter}</b>{i.acceptance_criteria ? ` · ${i.acceptance_criteria}` : ""}</li>)}</ol>
        </>
      ) : null}

      {editable && run && run.results.some((r) => r.result === "FAIL" && !withDefect.has(r.id)) && canRaise && (
        <div className="mm-pill-row">
          {run.results.filter((r) => r.result === "FAIL" && !withDefect.has(r.id)).map((r) => (
            <button key={r.id} type="button" className="button button-outline button-sm" onClick={() => { action.clear(); setRaising(r.id); }}>Raise defect: {r.parameter}</button>
          ))}
        </div>
      )}
      {raising && (
        <Form title="Raise a defect from the failed check" busy={action.busy} error={action.error} submit="Raise defect" onCancel={() => setRaising(null)}
          note="Severity and the recommended action default to what the checklist states for this check."
          fields={[{ name: "severity", label: "Severity", type: "select", options: options?.severities || [], placeholder: "As the checklist states" }, { name: "target_date", label: "Target resolution date", type: "date" }, { name: "description", label: "Description", type: "textarea", placeholder: "Defaults to the observation recorded on the check" }]}
          onSubmit={(body) => action.run(() => createDefect({ ...body, result_id: raising }))} />
      )}
    </div>
  );
}
