// Shared pieces of the maintenance pages: acting user, state and provenance badges, forms, actions and history.
import React, { useEffect, useState } from "react";
import { AlertCircle, Info, Loader2, Search, UserRound, X } from "lucide-react";
import { getUsers, setActingUser, useActingUser } from "./maintenanceApi.js";
import { Badge, Select, useLoad, words } from "../inventory/ui.jsx";
import "./maintenance.css";

export const DEMO_LABEL = "Demonstration – Not Verified";

const TONES = {
  planned: "neutral", work_order_raised: "brand", completed: "ok", cancelled: "neutral",
  open: "warn", assigned: "brand", in_progress: "brand", pending_approval: "warn", rework: "bad", approved: "ok", rejected: "bad",
  submitted: "warn", resolved: "ok", closed: "ok", pending: "warn", verified: "ok", returned: "bad", draft: "neutral", final: "ok", retired: "neutral",
  overdue: "bad", due_today: "warn", upcoming: "brand"
};
const LABELS = { pending_approval: "Pending manager approval", work_order_raised: "Work order raised", rework: "Returned for rework", returned: "Returned for rework", submitted: "Submitted for review", due_today: "Due today" };

export const stateLabel = (value) => LABELS[value] || words(value);

export function State({ value }) {
  if (!value) return null;
  return <Badge tone={TONES[value] || "neutral"}>{stateLabel(value)}</Badge>;
}

const SEVERITY = { Critical: "bad", High: "warn", Medium: "brand", Low: "neutral" };
export function Severity({ value }) {
  return value ? <Badge tone={SEVERITY[value] || "neutral"}>{value}</Badge> : <span className="ni-missing">Not stated</span>;
}

// Where a record comes from, as quiet metadata on a record's own page. Lists do not repeat it.
export const SOURCE_LABEL = { demonstration: "Demonstration dataset", reference: "Reference library", source_inventory: "Operator source files", operational: "Recorded in KNOT" };
export function Prov({ value }) {
  return SOURCE_LABEL[value] ? <span className="mm-source" title="Record source">{SOURCE_LABEL[value]}</span> : null;
}

// What a set of figures is counted from: one quiet line under the figures.
export function Disclosure({ text }) {
  if (!text) return null;
  return <p className="ni-note mm-disclosure"><Info size={13} /> {text}</p>;
}

// "12,345 demonstration · 3 operational" under a figure, so no total is read as operational history.
export function compositionText(c) {
  if (!c) return "";
  const parts = [];
  if (c.operational) parts.push(`${c.operational.toLocaleString()} recorded in KNOT`);
  if (c.demonstration) parts.push(`${c.demonstration.toLocaleString()} from the demonstration dataset`);
  return parts.join(" · ") || "No records";
}

export const day = (value) => (value ? String(value).slice(0, 10) : null);
export const moment = (value) => (value ? String(value).slice(0, 16).replace("T", " ") : null);

export function AssetCell({ asset, onOpen }) {
  if (!asset) return <span className="ni-missing">Site level</span>;
  return (
    <span className="mm-asset">
      {onOpen ? <button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); onOpen(asset.id); }}>{asset.asset_ref}</button> : asset.asset_ref}
      <small>{asset.equipment_type?.name}</small>
    </span>
  );
}

export function SiteCell({ site, onOpen }) {
  if (!site) return null;
  return (
    <span className="mm-asset">
      {onOpen ? <button type="button" className="link-button" onClick={(e) => { e.stopPropagation(); onOpen(site.id); }}>{site.site_id}</button> : site.site_id}
      <small>{site.name || "Unnamed site"}</small>
    </span>
  );
}

// ---- acting user

const ROLE_NOTE = { technician: "Technician", manager: "Manager", administrator: "Administrator" };
export const canAct = (user, ...roles) => Boolean(user) && (user.role === "administrator" || roles.includes(user.role));

// Who the next change is recorded against. The list comes from the backend; choosing a name is not a sign-in.
export function UserBar() {
  const user = useActingUser();
  const { data } = useLoad(() => getUsers(), []);
  const users = data?.items || [];
  const pick = (value) => setActingUser(users.find((u) => String(u.id) === value) || null);
  return (
    <div className="mm-userbar">
      <UserRound size={14} />
      <span>Acting as</span>
      <Select value={user ? String(user.id) : ""} onChange={pick} label="Acting user">
        <option value="">Viewing only</option>
        {["administrator", "manager", "technician"].map((role) => (
          <optgroup key={role} label={`${ROLE_NOTE[role]}s`}>
            {users.filter((u) => u.role === role).map((u) => <option key={u.id} value={u.id}>{u.name}{u.region ? ` · ${u.region}` : ""}</option>)}
          </optgroup>
        ))}
      </Select>
      {user && <Badge tone="brand">{ROLE_NOTE[user.role]}</Badge>}
      <small>Names the user recorded in the audit history. This is not a sign-in.</small>
    </div>
  );
}

// ---- actions

// Runs a change, then `after`. Keeps the error the backend gives, with its list of what is missing.
export function useAction(after) {
  const [state, setState] = useState({ busy: false, error: null });
  const run = async (fn) => {
    setState({ busy: true, error: null });
    try {
      const result = await fn();
      setState({ busy: false, error: null });
      if (after) after(result);
      return result;
    } catch (err) {
      setState({ busy: false, error: err });
      return null;
    }
  };
  return { ...state, run, clear: () => setState({ busy: false, error: null }) };
}

export function ActionError({ error, onClose }) {
  if (!error) return null;
  const title = error.status === 401 ? "Choose who is acting first" : error.status === 403 ? "Not permitted for this user" : error.status === 409 ? "Not possible in the current state" : "The change was not saved";
  return (
    <div className="notice is-error" role="alert">
      <AlertCircle size={15} />
      <span>
        <b>{title}</b>{error.message}
        {error.details?.length > 0 && <ul className="mm-errors">{error.details.map((d) => <li key={typeof d === "string" ? d : JSON.stringify(d)}>{typeof d === "string" ? d : d.msg || JSON.stringify(d)}</li>)}</ul>}
      </span>
      {onClose && <button type="button" onClick={onClose} aria-label="Dismiss"><X size={14} /></button>}
    </div>
  );
}

// A form from a list of fields: { name, label, type, options, required, placeholder, help }.
// type: text (default), textarea, date, number, select, checkbox, file. Empty optional values are left out.
export function Form({ title, fields, initial = {}, submit = "Save", onSubmit, onCancel, busy, error, note }) {
  const [values, setValues] = useState(() => ({ ...Object.fromEntries(fields.map((f) => [f.name, f.type === "checkbox" ? false : ""])), ...initial }));
  const set = (name, value) => setValues((v) => ({ ...v, [name]: value }));
  const missing = fields.filter((f) => f.required && (values[f.name] === "" || values[f.name] === null || values[f.name] === undefined));
  const send = (e) => {
    e.preventDefault();
    const body = {};
    fields.forEach((f) => {
      const value = values[f.name];
      if (f.type === "checkbox") body[f.name] = Boolean(value);
      else if (value === "" || value === null || value === undefined) return;
      else if (f.type === "number" || f.numeric) body[f.name] = Number(value);
      else body[f.name] = typeof value === "string" ? value.trim() : value;
    });
    onSubmit(body);
  };
  return (
    <form className="mm-form" onSubmit={send}>
      {title && <p className="ni-sub">{title}</p>}
      <div className="mm-fields">
        {fields.map((f) => (
          <label key={f.name} className={`mm-field ${f.type === "textarea" || f.wide ? "is-wide" : ""} ${f.type === "checkbox" ? "is-check" : ""}`}>
            <span>{f.label}{f.required && <em> *</em>}</span>
            {f.type === "textarea" ? <textarea rows={2} value={values[f.name]} maxLength={f.max || 2000} placeholder={f.placeholder} onChange={(e) => set(f.name, e.target.value)} />
              : f.type === "select" ? (
                <select value={values[f.name]} onChange={(e) => set(f.name, e.target.value)}>
                  {!f.required || values[f.name] === "" ? <option value="">{f.placeholder || "—"}</option> : null}
                  {f.options.map((o) => <option key={o.value ?? o} value={o.value ?? o}>{o.label ?? words(o)}</option>)}
                </select>
              ) : f.type === "checkbox" ? <input type="checkbox" checked={Boolean(values[f.name])} onChange={(e) => set(f.name, e.target.checked)} />
                : f.type === "file" ? <input type="file" accept={f.accept} onChange={(e) => set(f.name, e.target.files?.[0] || "")} />
                  : <input type={f.type || "text"} value={values[f.name]} min={f.min} max={f.max} maxLength={f.type ? undefined : f.max || 300} placeholder={f.placeholder} onChange={(e) => set(f.name, e.target.value)} />}
            {f.help && <small>{f.help}</small>}
          </label>
        ))}
      </div>
      {note && <p className="ni-note">{note}</p>}
      <ActionError error={error} />
      <div className="mm-actions">
        <button type="submit" className="button button-primary button-sm" disabled={busy || missing.length > 0}>{busy && <Loader2 size={13} className="spin" />}{submit}</button>
        {onCancel && <button type="button" className="button button-outline button-sm" onClick={onCancel} disabled={busy}>Cancel</button>}
      </div>
    </form>
  );
}

// Audit history of one record: who did what, when, and why. Newest first.
export function History({ items, title = "History" }) {
  if (!items || items.length === 0) return <p className="ni-note">No change has been recorded in the application for this record.</p>;
  return (
    <div>
      <p className="ni-sub">{title}</p>
      <ul className="mm-history">
        {items.map((e) => (
          <li key={e.id}>
            <b>{words(e.action)}</b>
            {e.from !== e.to && (e.from || e.to) ? <span> · {e.from ? `${stateLabel(String(e.from).toLowerCase())} → ` : ""}{e.to ? stateLabel(String(e.to).toLowerCase()) : ""}</span> : null}
            <span className="mm-who"> · {e.user}{e.role ? ` (${e.role})` : ""} · {moment(e.at)}</span>
            {e.comment && <p>{e.comment}</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}

// Search text that reaches the list 300 ms after typing stops.
export function useSearch(onChange) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(text.trim());
      if (onChange) onChange();
    }, 300);
    return () => clearTimeout(timer);
  }, [text]);
  return { text, setText, q };
}

export function SearchBox({ search, placeholder }) {
  return (
    <div className="search-box">
      <Search size={14} />
      <input value={search.text} onChange={(e) => search.setText(e.target.value)} placeholder={placeholder} aria-label={placeholder} maxLength={120} />
      {search.text && <button type="button" onClick={() => search.setText("")} aria-label="Clear search"><X size={13} /></button>}
    </div>
  );
}

// The filters most lists share: region, equipment type and record type.
export function CommonFilters({ options, filters, set }) {
  return (
    <>
      <Select value={filters.region || ""} onChange={set("region")} label="Region">
        <option value="">All regions</option>
        {(options?.regions || []).map((r) => <option key={r} value={r}>{r}</option>)}
      </Select>
      <Select value={filters.equipmentType || ""} onChange={set("equipmentType")} label="Equipment type">
        <option value="">All equipment types</option>
        {(options?.equipment_types || []).map((t) => <option key={t.code} value={t.code}>{t.name}</option>)}
      </Select>
    </>
  );
}

export function Composition({ value, noun }) {
  if (!value) return null;
  return <p className="ni-note mm-composition">Record source of the {noun} counted here: {compositionText(value)}.</p>;
}

export function Tabs({ tabs, value, onChange, label }) {
  return (
    <div className="seg" role="tablist" aria-label={label}>
      {tabs.map(([id, text]) => <button key={id} type="button" role="tab" aria-selected={value === id} className={value === id ? "is-active" : ""} onClick={() => onChange(id)}>{text}</button>)}
    </div>
  );
}

// Uploaded files of a record. A placeholder from the demonstration dataset is listed as what it is: no file.
export function Files({ files = [], placeholders = [], onOpen }) {
  return (
    <ul className="mm-files">
      {files.map((f) => (
        <li key={f.id}>
          <button type="button" className="link-button" onClick={() => onOpen(f.id)}>{f.name}</button>
          <span> · {words(f.category)} · {(f.size_bytes / 1024).toFixed(0)} KB · {f.uploaded_by} · {moment(f.uploaded_at)}</span>
          {f.note && <p>{f.note}</p>}
        </li>
      ))}
      {placeholders.map((p) => (
        <li key={`p${p.id}`} className="is-placeholder">
          <span>{p.reference} · placeholder only: no photograph or document was uploaded</span>
        </li>
      ))}
      {files.length === 0 && placeholders.length === 0 && <li className="is-placeholder"><span>No evidence has been uploaded.</span></li>}
    </ul>
  );
}
