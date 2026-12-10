// Shared pieces of the inventory pages: loading state, missing-value marker, pager, distribution bars.
import React, { useEffect, useState } from "react";
import { AlertCircle, ArrowDown, ArrowUp, ChevronDown, ChevronLeft, ChevronRight, Loader2 } from "lucide-react";
import "./inventory.css";

export const NOT_AVAILABLE = "Not available in source";
export const PAGE_SIZES = [25, 50, 100];

export const fmt = (n) => (typeof n === "number" ? n.toLocaleString() : "—");
export const isBlank = (v) => v === null || v === undefined || v === "";

// "site_id_missing" -> "Site id missing"; used for codes and keys that come from the database.
export const words = (code) => {
  const text = String(code || "").replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

export const COORDINATE_STATUS = {
  original: ["ok", "As supplied"],
  corrected: ["warn", "Corrected"],
  needs_confirmation: ["bad", "Needs confirmation"]
};

// Runs `loader` whenever `deps` change; a response that arrives after a newer request is ignored.
export function useLoad(loader, deps) {
  const [state, setState] = useState({ data: null, error: "", loading: true });
  useEffect(() => {
    let current = true;
    setState((s) => ({ ...s, error: "", loading: true }));
    loader()
      .then((data) => current && setState({ data, error: "", loading: false }))
      .catch((err) => current && setState({ data: null, error: err.message || "The request failed.", loading: false }));
    return () => {
      current = false;
    };
  }, deps);
  return state;
}

export function Missing({ text = NOT_AVAILABLE }) {
  return <span className="ni-missing">{text}</span>;
}

export function Value({ value, unit }) {
  if (isBlank(value)) return <Missing />;
  const text = typeof value === "boolean" ? (value ? "Yes" : "No") : typeof value === "number" ? value.toLocaleString(undefined, { maximumFractionDigits: 6 }) : String(value);
  return <>{text}{unit ? ` ${unit}` : ""}</>;
}

export function Badge({ tone = "neutral", children }) {
  return <span className={`badge is-${tone}`}>{children}</span>;
}

export function Verified({ verified }) {
  return verified ? <Badge tone="ok">Verified</Badge> : <Badge tone="neutral">Not verified</Badge>;
}

export function LoadState({ loading, error, children }) {
  if (error) {
    const offline = /fetch|network/i.test(error);
    return (
      <div className="notice is-error">
        <AlertCircle size={15} />
        <span><b>The inventory could not be loaded</b>{offline ? "The backend is not reachable. Start it and try again." : error}</span>
      </div>
    );
  }
  if (loading && !children) return <div className="ni-loading"><Loader2 size={15} className="spin" /> Loading…</div>;
  return children || null;
}

export function Kpi({ label, value, sub, tone }) {
  return (
    <div className={`kpi ${tone ? `is-${tone}` : ""}`}>
      <span>{label}</span>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
    </div>
  );
}

// Horizontal bars for one measure across categories. Each bar is labelled with its value. With `onSelect`, a bar
// that has records opens them (rows marked `inert` stay plain text). `limit` shows the largest rows first.
export function Bars({ rows, unit, emptyNote, onSelect, limit }) {
  const [all, setAll] = useState(false);
  const max = Math.max(1, ...rows.map((r) => r.value));
  const shown = limit && !all ? rows.slice(0, limit) : rows;
  return (
    <>
      <ul className="ni-bars">
        {shown.map((r) => (
          <li key={r.label} className={r.value ? "" : "is-empty"}>
            {onSelect && r.value && !r.inert
              ? <button type="button" className="ni-bar-label ni-bar-link" title={`Open: ${r.label}`} onClick={() => onSelect(r)}>{r.label}</button>
              : <span className="ni-bar-label" title={r.label}>{r.label}</span>}
            <span className="ni-bar-track"><i style={{ width: `${(r.value / max) * 100}%` }} /></span>
            <span className="ni-bar-value">{r.value ? fmt(r.value) : (emptyNote || "0")}</span>
          </li>
        ))}
        {rows.length === 0 && <li className="is-empty"><span className="ni-bar-label">No {unit || "records"}</span></li>}
      </ul>
      {limit && rows.length > limit && (
        <button type="button" className="link-button ni-more" onClick={() => setAll(!all)}>
          {all ? `Show the largest ${limit}` : `Show all ${fmt(rows.length)}`}
        </button>
      )}
    </>
  );
}

// Label and value rows. A field the source does not state is left out of the table and named once underneath,
// so a record is not a column of repeated "not available" lines and the limitation is still disclosed.
// Each row: [label, value, node?]; `node` replaces the plain rendering of a stated value.
export function FieldRows({ rows, note = "Not stated in the source" }) {
  const blank = ([, value]) => isBlank(value) || (Array.isArray(value) && value.length === 0);
  const stated = rows.filter((row) => !blank(row));
  const missing = rows.filter(blank).map(([label]) => label);
  return (
    <>
      <table className="kv-table">
        <tbody>{stated.map(([label, value, node]) => <tr key={label}><th>{label}</th><td>{node ?? <Value value={value} />}</td></tr>)}</tbody>
      </table>
      {missing.length > 0 && <p className="ni-note ni-unstated"><b>{note}:</b> {missing.join(", ")}.</p>}
    </>
  );
}

// Column header that sorts the list on the server.
export function SortTh({ label, column, sort, order, onSort, className = "" }) {
  const active = sort === column;
  return (
    <th className={className} aria-sort={active ? (order === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" className={`ni-sort ${active ? "is-active" : ""}`} onClick={() => onSort(column, active && order === "asc" ? "desc" : "asc")}>
        {label}{active && (order === "asc" ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
      </button>
    </th>
  );
}

// Where the page sits: earlier entries are links, the last is the current record.
export function Crumbs({ items }) {
  return (
    <nav className="ni-crumbs" aria-label="Breadcrumb">
      {items.map((item, i) => (
        <span key={item.label}>
          {i > 0 && <ChevronRight size={12} />}
          {item.onClick ? <button type="button" className="link-button" onClick={item.onClick}>{item.label}</button> : <b>{item.label}</b>}
        </span>
      ))}
    </nav>
  );
}

export function Select({ value, onChange, label, children }) {
  return (
    <div className="select-box">
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>{children}</select>
      <ChevronDown size={14} />
    </div>
  );
}

export function Pager({ data, noun, total, setPage, pageSize, setPageSize }) {
  const first = data && data.matching ? (data.page - 1) * data.page_size + 1 : 0;
  const last = data ? Math.min(data.page * data.page_size, data.matching) : 0;
  return (
    <div className="pager">
      <span>
        {data ? `Showing ${fmt(first)}–${fmt(last)} of ${fmt(data.matching)} ${noun}` : "Loading…"}
        {data && typeof total === "number" && total !== data.matching ? ` (${fmt(total)} in total)` : ""}
      </span>
      <div className="pager-controls">
        {setPageSize && (
          <div className="select-box compact">
            <select value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))} aria-label="Rows per page">
              {PAGE_SIZES.map((n) => <option key={n} value={n}>{n} per page</option>)}
            </select>
            <ChevronDown size={14} />
          </div>
        )}
        <button type="button" className="button button-outline" disabled={!data || data.page <= 1} onClick={() => setPage(data.page - 1)} aria-label="Previous page">
          <ChevronLeft size={14} />
        </button>
        <span className="page-label">Page {data?.page || 1} of {data?.pages || 1}</span>
        <button type="button" className="button button-outline" disabled={!data || data.page >= data.pages} onClick={() => setPage(data.page + 1)} aria-label="Next page">
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  );
}

export function SourceRef({ source }) {
  if (!source || isBlank(source.file)) return <Missing text="No source recorded" />;
  return <span className="ni-source">{source.file} · {source.sheet} · row {source.row}</span>;
}
