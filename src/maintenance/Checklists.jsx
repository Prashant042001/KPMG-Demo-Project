// Checklist Library: reusable inspection checklists by equipment, with their checks, versions and effective dates.
// Reference content: a checklist says what to inspect; it is not a record that an inspection was performed.
import React, { useState } from "react";
import { Plus } from "lucide-react";
import {
  addChecklistItem, createChecklist, getChecklist, getChecklists, getOptions, newChecklistVersion, updateChecklist, updateChecklistItem, useActingUser
} from "./maintenanceApi.js";
import { Badge, FieldRows, LoadState, Select, fmt, useLoad, words } from "../inventory/ui.jsx";
import { ActionError, Form, History, Prov, SearchBox, Severity, canAct, useAction, useSearch } from "./mui.jsx";

export default function Checklists() {
  const user = useActingUser();
  const admin = canAct(user);
  const search = useSearch();
  const [filters, setFilters] = useState({ category: "", equipmentType: "", active: "true" });
  const [version, setVersion] = useState(0);
  const [selected, setSelected] = useState(null);
  const [creating, setCreating] = useState(false);
  const options = useLoad(() => getOptions(), []).data;
  const { data, error, loading } = useLoad(() => getChecklists({ ...filters, q: search.q }), [filters, search.q, version]);
  const action = useAction((made) => { setCreating(false); setVersion((v) => v + 1); if (made?.id) setSelected(made.id); });
  const set = (key) => (value) => setFilters({ ...filters, [key]: value });
  const types = (options?.equipment_types || []).map((t) => ({ value: t.code, label: t.name }));
  const rows = data?.items || [];
  return (
    <div className="mm-stack">
      <section className="card">
        <div className="ni-toolbar">
          <SearchBox search={search} placeholder="Search by equipment or checklist reference" />
          {admin && <button type="button" className="button button-primary button-sm" onClick={() => { action.clear(); setCreating(!creating); }}><Plus size={13} /> New checklist</button>}
        </div>
        {creating && <Form title="New checklist" busy={action.busy} error={action.error} submit="Create checklist" onCancel={() => setCreating(false)}
          note="Checks are added once the checklist exists. A checklist can be used by any operator."
          fields={[{ name: "equipment_name", label: "Equipment the checklist is for", required: true }, { name: "equipment_type", label: "Equipment type", type: "select", options: types, placeholder: "Not linked to a type" },
            { name: "category", label: "Category" }, { name: "sub_category", label: "Sub-category" }, { name: "routine_frequency", label: "Routine frequency" }, { name: "detailed_frequency", label: "Detailed frequency" }, { name: "effective_from", label: "Effective from", type: "date" }]}
          onSubmit={(body) => action.run(() => createChecklist(body))} />}
        <div className="ni-toolbar">
          <Select value={filters.category} onChange={set("category")} label="Category">
            <option value="">All categories</option>
            {(data?.categories || []).map((c) => <option key={c} value={c}>{c}</option>)}
          </Select>
          <Select value={filters.equipmentType} onChange={set("equipmentType")} label="Equipment type">
            <option value="">All equipment types</option>
            {types.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </Select>
          <Select value={filters.active} onChange={set("active")} label="Versions">
            <option value="true">Active versions</option><option value="false">Superseded or inactive</option><option value="">All versions</option>
          </Select>
        </div>
        <LoadState error={error} loading={loading}>
          {data && (
            <>
              <p className="ni-note">{data.note} {fmt(data.matching)} of {fmt(data.total)} checklists shown; {fmt(data.parameters)} checks in the library.</p>
              <div className="table-scroll">
                <table className="results-table ni-table">
                  <thead><tr><th>Checklist</th><th>Equipment</th><th>Category</th><th>Equipment type</th><th>Routine frequency</th><th className="num">Checks</th><th>Version</th><th>Effective</th><th>Status</th></tr></thead>
                  <tbody>
                    {rows.map((c) => (
                      <tr key={c.id} className={`is-clickable ${selected === c.id ? "is-selected" : ""}`} onClick={() => setSelected(c.id)}>
                        <td><button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); setSelected(c.id); }}>{c.reference || `CL-${c.id}`}</button></td>
                        <td className="strong">{c.equipment_name}</td><td>{[c.category, c.sub_category].filter(Boolean).join(" · ") || "—"}</td>
                        <td>{c.equipment_type?.name || <span className="ni-missing">Not linked</span>}</td><td className="wrap">{c.routine_frequency || "—"}</td>
                        <td className="num">{c.item_count}</td><td>v{c.version}</td><td>{c.effective_from || "—"}{c.effective_to ? ` to ${c.effective_to}` : ""}</td>
                        <td>{c.is_active ? <Badge tone="ok">Active</Badge> : <Badge tone="neutral">Inactive</Badge>}</td>
                      </tr>
                    ))}
                    {rows.length === 0 && <tr><td colSpan={9} className="empty-row">No checklist matches the current search and filters.</td></tr>}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </LoadState>
      </section>
      {selected && <ChecklistDetail key={selected} templateId={selected} admin={admin} types={types} options={options} onClose={() => setSelected(null)} onChanged={() => setVersion((v) => v + 1)} onOpen={setSelected} />}
    </div>
  );
}

export function ChecklistDetail({ templateId, admin, types, options, onClose, onChanged, onOpen }) {
  const [version, setVersion] = useState(0);
  const [panel, setPanel] = useState(null);
  const { data: c, error, loading } = useLoad(() => getChecklist(templateId), [templateId, version]);
  const action = useAction((result) => { const was = panel; setPanel(null); setVersion((v) => v + 1); onChanged(); if (was === "version" && result?.id) onOpen(result.id); });
  const toggle = (name) => { action.clear(); setPanel(panel === name ? null : name); };
  return (
    <section className="card mm-detail" aria-label="Checklist">
      <LoadState error={error} loading={loading}>
        {c && (
          <>
            <div className="ni-head">
              <h2>{c.equipment_name}</h2><Badge tone="neutral">Version {c.version}</Badge>{c.is_active ? <Badge tone="ok">Active</Badge> : <Badge tone="neutral">Inactive</Badge>}<Prov value={c.provenance} />
              <button type="button" className="link-button" onClick={onClose}>Close</button>
            </div>
            <FieldRows note="Not stated" rows={[
              ["Reference", c.reference], ["Category", [c.category, c.sub_category].filter(Boolean).join(" · ")], ["Equipment type", c.equipment_type?.name],
              ["Routine frequency", c.routine_frequency], ["Detailed frequency", c.detailed_frequency], ["Basis of the frequency", c.frequency_basis],
              ["Effective from", c.effective_from], ["Effective to", c.effective_to], ["Inspections recorded on this version", c.used_in_inspections, fmt(c.used_in_inspections)]
            ]} />
            {admin ? (
              <div className="mm-actions">
                <button type="button" className="button button-outline button-sm" onClick={() => toggle("item")}>Add a check</button>
                <button type="button" className="button button-outline button-sm" onClick={() => toggle("edit")}>Edit details</button>
                {c.is_active && <button type="button" className="button button-outline button-sm" onClick={() => toggle("version")}>Start a new version</button>}
              </div>
            ) : <p className="ni-note">An administrator maintains the library.</p>}
            {!panel && <ActionError error={action.error} onClose={action.clear} />}
            {panel === "item" && <Form title="New check" busy={action.busy} error={action.error} submit="Add check" onCancel={() => setPanel(null)} initial={{ response_type: "pass_fail", is_mandatory: true }}
              fields={[{ name: "parameter", label: "What is checked", required: true, wide: true }, { name: "method", label: "Method" }, { name: "acceptance_criteria", label: "Acceptance criteria" },
                { name: "response_type", label: "Response", type: "select", required: true, options: options?.response_types || ["pass_fail", "measurement", "text"] }, { name: "unit", label: "Unit of the measurement" },
                { name: "risk_severity", label: "Severity if failed", type: "select", options: options?.severities || [], placeholder: "Not stated" }, { name: "is_mandatory", label: "Mandatory", type: "checkbox" },
                { name: "instructions", label: "Instructions", type: "textarea" }, { name: "corrective_action", label: "Recommended corrective action", type: "textarea" }, { name: "evidence_required", label: "Evidence required", wide: true }]}
              onSubmit={(body) => action.run(() => addChecklistItem(c.id, body))} />}
            {panel === "edit" && <Form title="Checklist details" busy={action.busy} error={action.error} onCancel={() => setPanel(null)}
              initial={{ equipment_type: c.equipment_type?.code || "", routine_frequency: c.routine_frequency || "", detailed_frequency: c.detailed_frequency || "", effective_from: c.effective_from || "", effective_to: c.effective_to || "", is_active: c.is_active }}
              fields={[{ name: "equipment_type", label: "Equipment type", type: "select", options: types, placeholder: "Unchanged" }, { name: "routine_frequency", label: "Routine frequency" }, { name: "detailed_frequency", label: "Detailed frequency" },
                { name: "effective_from", label: "Effective from", type: "date" }, { name: "effective_to", label: "Effective to", type: "date" }, { name: "is_active", label: "Active", type: "checkbox" }, { name: "comment", label: "Comment", wide: true }]}
              onSubmit={(body) => action.run(() => updateChecklist(c.id, body))} />}
            {panel === "version" && <Form title="New version" busy={action.busy} error={action.error} submit="Create version" onCancel={() => setPanel(null)}
              note="The new version copies the active checks. This version is closed the day before; inspections already recorded stay on the version they used."
              fields={[{ name: "effective_from", label: "Effective from", type: "date", required: true }, { name: "comment", label: "Reason for the revision", wide: true }]}
              onSubmit={(body) => action.run(() => newChecklistVersion(c.id, body))} />}

            <div className="table-scroll">
              <table className="results-table ni-table mm-check">
                <thead><tr><th>#</th><th>Check</th><th>Acceptance criteria</th><th>Response</th><th>Severity if failed</th><th>Recommended action</th><th>Required</th>{admin && <th />}</tr></thead>
                <tbody>
                  {c.items.map((i) => <ItemRow key={i.id} item={i} admin={admin} onChanged={() => setVersion((v) => v + 1)} />)}
                  {c.items.length === 0 && <tr><td colSpan={admin ? 8 : 7} className="empty-row">This checklist has no checks yet.</td></tr>}
                </tbody>
              </table>
            </div>
            <History items={c.history} />
          </>
        )}
      </LoadState>
    </section>
  );
}

function ItemRow({ item: i, admin, onChanged }) {
  const action = useAction(onChanged);
  return (
    <tr className={i.is_active ? "" : "is-conflict"}>
      <td>{i.position}</td>
      <td className="mm-param"><b>{i.parameter}</b>{!i.is_active && <em> (withdrawn)</em>}<small>{[i.method, i.instructions, i.safety_note && `Safety: ${i.safety_note}`, i.evidence_required && `Evidence: ${i.evidence_required}`].filter(Boolean).join(" · ")}</small>
        {action.error && <small className="ni-missing">{action.error.message}</small>}</td>
      <td className="mm-param">{i.acceptance_criteria || "—"}</td>
      <td>{words(i.response_type)}{i.unit ? ` (${i.unit})` : ""}</td>
      <td><Severity value={i.risk_severity} /></td>
      <td className="mm-param">{i.corrective_action || "—"}</td>
      <td>{i.is_mandatory ? "Mandatory" : "Optional"}</td>
      {admin && (
        <td>
          <button type="button" className="link-button" disabled={action.busy} onClick={() => action.run(() => updateChecklistItem(i.id, { is_mandatory: !i.is_mandatory }))}>Make {i.is_mandatory ? "optional" : "mandatory"}</button>{" · "}
          <button type="button" className="link-button" disabled={action.busy} onClick={() => action.run(() => updateChecklistItem(i.id, { is_active: !i.is_active }))}>{i.is_active ? "Withdraw" : "Restore"}</button>
        </td>
      )}
    </tr>
  );
}
