import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle, AlertTriangle, BarChart3, Columns3, Download, FlaskConical, Info, Loader2, Play, Search, ShieldAlert, X
} from "lucide-react";
import { analyseData, runAnalyticsQuery } from "./api.js";

const fmt = (n) => (typeof n === "number" ? n.toLocaleString(undefined, { maximumFractionDigits: 2 }) : n ?? "—");

const SEVERITY = {
  high: ["bad", "High", ShieldAlert],
  medium: ["warn", "Medium", AlertTriangle],
  low: ["neutral", "Low", AlertCircle],
  info: ["neutral", "Info", Info]
};

// The four building blocks of a custom check. `keys` / `values` / `column` say which column pickers each one needs.
const CHECKS = {
  group: {
    label: "Count or total by group",
    hint: "How many rows, distinct values or what total falls under each value of the chosen column(s).",
    keys: "Group by", measure: true
  },
  multi: {
    label: "More than one value",
    hint: "Finds records that should have a single value but have several, e.g. one site with two locations or one vendor with two bank accounts.",
    keys: "For each", values: "Flag when there is more than one"
  },
  duplicates: {
    label: "Repeated values",
    hint: "Finds values (or combinations of values) that occur on more than one row.",
    keys: "Columns that should be unique"
  },
  filter: {
    label: "Filter rows",
    hint: "Lists the rows where a column is blank, matches a value or is above / below a number.",
    column: "Column"
  }
};
const MEASURES = [["rows", "Number of rows"], ["distinct", "Distinct values of"], ["sum", "Total of"], ["avg", "Average of"]];
const FILTERS = [["blank", "is blank"], ["not_blank", "is not blank"], ["equals", "equals"], ["contains", "contains"], ["gt", "is greater than"], ["lt", "is less than"]];

function toCsv(result) {
  const cell = (v) => {
    const s = String(v ?? "");
    // Leading = + - @ would be run as a formula by spreadsheet software; prefix them so they stay text.
    const safe = /^[=+\-@]/.test(s) && Number.isNaN(Number(s)) ? `'${s}` : s;
    return /[",\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
  };
  return [result.columns, ...result.rows].map((r) => r.map(cell).join(",")).join("\r\n");
}

function downloadCsv(result) {
  const url = URL.createObjectURL(new Blob(["﻿" + toCsv(result)], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${result.title.replace(/[^A-Za-z0-9]+/g, "_").slice(0, 60)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

/* Columns are picked one at a time and shown as removable chips, so any number can be combined. */
function ColumnPicker({ label, columns, value, onChange, single, numericOnly }) {
  const options = columns.filter((c) => c.role !== "empty" && (!numericOnly || c.type === "number"));
  if (single) {
    return (
      <label className="an-pick">
        <span>{label}</span>
        <select value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}>
          <option value="">Choose a column…</option>
          {options.map((c) => <option key={c.index} value={c.index}>{c.name} · {c.role_label}</option>)}
        </select>
      </label>
    );
  }
  return (
    <div className="an-pick">
      <span>{label}</span>
      <div className="an-chips">
        {value.map((i) => (
          <span key={i} className="an-chip">{columns[i].name}
            <button type="button" aria-label={`Remove ${columns[i].name}`} onClick={() => onChange(value.filter((v) => v !== i))}><X size={11} /></button>
          </span>
        ))}
        <select value="" aria-label={`Add a column to ${label}`} onChange={(e) => e.target.value !== "" && onChange([...value, Number(e.target.value)])}>
          <option value="">{value.length ? "Add another…" : "Choose a column…"}</option>
          {options.filter((c) => !value.includes(c.index)).map((c) => <option key={c.index} value={c.index}>{c.name} · {c.role_label}</option>)}
        </select>
      </div>
    </div>
  );
}

function Bars({ chart, onOpen }) {
  const max = Math.max(...chart.items.map((i) => Math.abs(i.value)), 1);
  const hidden = chart.groups - chart.items.length;
  return (
    <div className="an-chart">
      <div className="an-chart-head">
        <b title={chart.title}>{chart.title}</b>
        {chart.query && <button type="button" className="link-button" onClick={() => onOpen(chart.query)}>Full table</button>}
      </div>
      <ul>
        {chart.items.map((i) => (
          <li key={i.label} title={`${i.label}: ${fmt(i.value)}`}>
            <span className="an-bar-label">{i.label}</span>
            <span className="an-bar-track"><i style={{ width: `${Math.max(1.5, (100 * Math.abs(i.value)) / max)}%` }} /></span>
            <span className="an-bar-value">{fmt(i.value)}</span>
          </li>
        ))}
      </ul>
      {hidden > 0 && <small>+ {fmt(hidden)} more · open the full table to see all</small>}
    </div>
  );
}

function Builder({ dataset, onRun, busy }) {
  const [type, setType] = useState("multi");
  const [keys, setKeys] = useState([]);
  const [values, setValues] = useState([]);
  const [op, setOp] = useState("rows");
  const [column, setColumn] = useState(null);
  const [filterOp, setFilterOp] = useState("blank");
  const [value, setValue] = useState("");
  const spec = CHECKS[type];

  // Column positions belong to one worksheet, so the selection is cleared when another worksheet is opened.
  useEffect(() => { setKeys([]); setValues([]); setColumn(null); }, [dataset.id]);

  const needsValue = type === "filter" && !["blank", "not_blank"].includes(filterOp);
  const ready = type === "filter" ? column !== null && (!needsValue || value.trim() !== "")
    : keys.length > 0 && (type !== "multi" || values.length > 0) && (type !== "group" || op === "rows" || column !== null);

  const run = () => onRun({
    dataset: dataset.id, type, keys, values,
    op: type === "filter" ? filterOp : type === "group" ? op : "rows",
    column: type === "filter" || (type === "group" && op !== "rows") ? column : null,
    value: needsValue ? value : ""
  });

  return (
    <section className="card">
      <div className="card-head">
        <div><h2><FlaskConical size={15} /> Build your own check</h2><p>Pick any columns of this data. Every check works on any worksheet.</p></div>
      </div>
      <div className="seg an-seg" role="tablist" aria-label="Check type">
        {Object.entries(CHECKS).map(([id, c]) => (
          <button key={id} type="button" role="tab" aria-selected={type === id} className={type === id ? "is-active" : ""}
            onClick={() => { setType(id); setColumn(null); }}>{c.label}</button>
        ))}
      </div>
      <p className="an-hint">{spec.hint}</p>
      <div className="an-builder">
        {spec.keys && <ColumnPicker label={spec.keys} columns={dataset.columns} value={keys} onChange={setKeys} />}
        {spec.values && <ColumnPicker label={spec.values} columns={dataset.columns} value={values} onChange={setValues} />}
        {spec.measure && (
          <label className="an-pick">
            <span>Measure</span>
            <select value={op} onChange={(e) => { setOp(e.target.value); setColumn(null); }}>
              {MEASURES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
        )}
        {spec.measure && op !== "rows" && (
          <ColumnPicker label="Column" columns={dataset.columns} value={column} onChange={setColumn} single numericOnly={op !== "distinct"} />
        )}
        {spec.column && <ColumnPicker label={spec.column} columns={dataset.columns} value={column} onChange={setColumn} single />}
        {type === "filter" && (
          <label className="an-pick">
            <span>Condition</span>
            <select value={filterOp} onChange={(e) => setFilterOp(e.target.value)}>
              {FILTERS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
        )}
        {needsValue && (
          <label className="an-pick">
            <span>Value</span>
            <input type="text" value={value} onChange={(e) => setValue(e.target.value)} placeholder={["gt", "lt"].includes(filterOp) ? "A number" : "Text to match"} />
          </label>
        )}
        <button type="button" className="button button-primary an-run" disabled={!ready || busy} onClick={run}>
          {busy ? <Loader2 size={14} className="spin" /> : <Play size={14} />} Run check
        </button>
      </div>
    </section>
  );
}

function ResultCard({ result, onClose, innerRef }) {
  return (
    <section className="card" ref={innerRef}>
      <div className="card-head">
        <div><h2><Search size={15} /> {result.title}</h2><p>{result.note}{result.truncated ? ` Showing the first ${fmt(result.rows.length)}.` : ""}</p></div>
        <div className="an-actions">
          <button type="button" className="button button-outline" disabled={!result.rows.length} onClick={() => downloadCsv(result)}><Download size={14} /> CSV</button>
          <button type="button" className="icon-btn ghost" aria-label="Close result" onClick={onClose}><X size={15} /></button>
        </div>
      </div>
      <div className="table-scroll">
        <table className="results-table an-table">
          <thead><tr>{result.columns.map((c, i) => <th key={i}>{c}</th>)}</tr></thead>
          <tbody>
            {result.rows.map((r, i) => (
              <tr key={i}>{r.map((v, j) => <td key={j} className={typeof v === "number" ? "num" : ""} title={String(v ?? "")}>{fmt(v)}</td>)}</tr>
            ))}
            {result.rows.length === 0 && <tr><td colSpan={result.columns.length} className="empty-row">Nothing found: the data passes this check.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/* Data analytics over whatever files are loaded on the Master Data page. `analysis` lives in the parent so it
   survives switching pages. */
export default function AnalyticsView({ files, analysis, setAnalysis }) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState(null);
  const [active, setActive] = useState(0);
  const [result, setResult] = useState(null);
  const [showAllColumns, setShowAllColumns] = useState(false);
  const resultRef = useRef(null);

  const fail = (err) => setError(err instanceof TypeError
    ? { message: "The processing backend is not reachable. Start the backend service and try again.", details: [] }
    : { message: err.message, details: err.details || [] });

  const analyse = async () => {
    setBusy("analyse");
    setError(null);
    setResult(null);
    try {
      setAnalysis(await analyseData(files));
      setActive(0);
    } catch (err) {
      fail(err);
    } finally {
      setBusy("");
    }
  };

  const runQuery = async (query) => {
    setBusy("query");
    setError(null);
    try {
      setResult(await runAnalyticsQuery(analysis.job_id, query));
      setTimeout(() => resultRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
    } catch (err) {
      // The loaded data is held in memory for a limited time; after that the files are analysed again.
      fail(err.status === 404 ? new Error("This analysis has expired. Analyse the data again to run more checks.") : err);
    } finally {
      setBusy("");
    }
  };

  const ds = analysis?.datasets?.[Math.min(active, (analysis?.datasets?.length || 1) - 1)];
  const flags = ds ? ds.flag_counts.high + ds.flag_counts.medium : 0;
  const columns = ds ? (showAllColumns ? ds.columns : ds.columns.slice(0, 12)) : [];

  return (
    <>
      <section className="card an-start">
        <div>
          <h2><BarChart3 size={15} /> Data analytics</h2>
          <p>Works on any data: every worksheet of the files above is read, its columns are recognised from their names and values, and breakdowns and red flags are worked out from what was found.</p>
        </div>
        <button type="button" className="button button-primary" disabled={!files.length || !!busy} onClick={analyse}>
          {busy === "analyse" ? <Loader2 size={14} className="spin" /> : <Play size={14} />}
          {busy === "analyse" ? "Analysing…" : analysis ? "Analyse again" : "Analyse data"}
        </button>
      </section>

      {!files.length && !analysis && <div className="notice"><AlertCircle size={15} /><span>Add at least one file above. Any of the three boxes works: analytics does not need a particular kind of data.</span></div>}
      {error && (
        <div className="notice is-error"><AlertCircle size={15} />
          <span><b>{error.message}</b>{error.details.length > 0 && <ul className="message-list">{error.details.map((d, i) => <li key={i}>{d}</li>)}</ul>}</span>
        </div>
      )}
      {analysis?.warnings?.length > 0 && (
        <div className="notice"><AlertTriangle size={15} /><span><b>Notes</b><ul className="message-list">{analysis.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></span></div>
      )}

      {ds && (
        <>
          {analysis.datasets.length > 1 && (
            <div className="filter-chips" role="tablist" aria-label="Worksheet">
              {analysis.datasets.map((d, i) => (
                <button key={d.id} type="button" role="tab" aria-selected={i === active} className={`chip ${i === active ? "is-active" : ""}`}
                  onClick={() => { setActive(i); setResult(null); setShowAllColumns(false); }}>
                  {d.file} · {d.sheet}<span className="chip-count">{fmt(d.rows)}</span>
                </button>
              ))}
            </div>
          )}

          <div className="kpi-row is-card">
            <div className="kpi"><span>Rows</span><strong>{fmt(ds.rows)}</strong><small>header on row {ds.header_row}</small></div>
            <div className="kpi"><span>Columns</span><strong>{fmt(ds.column_count)}</strong><small>{ds.completeness_pct}% of cells filled</small></div>
            <div className={`kpi ${flags ? "is-bad" : "is-ok"}`}><span>Red flags</span><strong>{fmt(flags)}</strong><small>{ds.flag_counts.high} high · {ds.flag_counts.medium} medium</small></div>
            {ds.highlights.slice(0, 3).map((h) => <div key={h.label} className="kpi"><span title={h.label}>{h.label}</span><strong>{fmt(h.value)}</strong></div>)}
          </div>

          <section className="card">
            <div className="card-head">
              <div><h2><ShieldAlert size={15} /> Red flags and findings</h2><p>Checks chosen from the columns recognised in this data. Open any finding to see the records behind it.</p></div>
            </div>
            {ds.findings.length === 0 ? <p className="gis-muted">No issues were found by the automatic checks.</p> : (
              <ul className="an-findings">
                {ds.findings.map((f, i) => {
                  const [tone, label, Icon] = SEVERITY[f.severity];
                  return (
                    <li key={i} className={`is-${f.severity}`}>
                      <span className={`badge is-${tone}`}><Icon size={12} /> {label}</span>
                      <div className="an-finding-body">
                        <b>{f.title}</b>
                        <p>{f.detail}</p>
                        {f.examples.length > 0 && <small>e.g. {f.examples.join("  ·  ")}</small>}
                      </div>
                      <strong className="an-count">{fmt(f.count)}</strong>
                      {f.query ? <button type="button" className="button button-outline button-sm" disabled={!!busy} onClick={() => runQuery(f.query)}>View</button> : <span />}
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {ds.breakdowns.length > 0 && (
            <section className="card">
              <div className="card-head">
                <div><h2><BarChart3 size={15} /> Breakdowns</h2><p>Counts and totals by the category and geography columns found in this data.</p></div>
              </div>
              <div className="an-charts">{ds.breakdowns.map((c) => <Bars key={c.title} chart={c} onOpen={runQuery} />)}</div>
            </section>
          )}

          <Builder dataset={ds} onRun={runQuery} busy={!!busy} />
          {result && <ResultCard result={result} onClose={() => setResult(null)} innerRef={resultRef} />}

          <section className="card">
            <div className="card-head">
              <div><h2><Columns3 size={15} /> Columns</h2><p>What each column was recognised as, from its header and its values.</p></div>
            </div>
            <div className="table-scroll">
              <table className="results-table an-table">
                <thead><tr><th>Column</th><th>Recognised as</th><th>Type</th><th className="num">Filled</th><th className="num">Distinct</th><th>Most common values</th></tr></thead>
                <tbody>
                  {columns.map((c) => (
                    <tr key={c.index}>
                      <td className="strong">{c.name}</td>
                      <td><span className={`badge is-${["text", "number", "empty"].includes(c.role) ? "neutral" : "brand"}`}>{c.role_label}</span></td>
                      <td>{c.type}</td>
                      <td className="num">{c.filled_pct}%</td>
                      <td className="num">{fmt(c.distinct)}</td>
                      <td className="an-top">{c.top.map((t) => `${t.value} (${fmt(t.count)})`).join("  ·  ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {ds.columns.length > 12 && (
              <button type="button" className="link-button" onClick={() => setShowAllColumns(!showAllColumns)}>
                {showAllColumns ? "Show fewer columns" : `Show all ${ds.columns.length} columns`}
              </button>
            )}
          </section>
        </>
      )}
    </>
  );
}
