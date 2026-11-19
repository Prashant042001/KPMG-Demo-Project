import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle, ArrowRight, Check, CircleSlash, Database, Download, FileImage, FileText, HelpCircle, Loader2,
  LockKeyhole, RefreshCw, ScanText, Search, ShieldAlert, UploadCloud, X
} from "lucide-react";
import { downloadOutput, getInvoiceResults, getJob, validateInvoices } from "./api.js";

const INVOICE_ACCEPT = ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.webp";
const DATA_ACCEPT = ".xlsx,.xls,.csv";

const STATUS = {
  matched: { label: "Matched", tone: "ok" },
  exception: { label: "Exception", tone: "bad" },
  review: { label: "Needs review", tone: "warn" },
  not_found: { label: "Not in data", tone: "info" },
  unreadable: { label: "Not readable", tone: "mute" }
};
const FILTERS = ["all", "exception", "review", "not_found", "matched", "unreadable"];
const CHECKS = [["vendor_name", "Vendor"], ["amount", "Amount"], ["bank", "Bank"]];

const money = (v) => (v == null ? "—" : `R ${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
const signed = (v) => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${money(Math.abs(v))}`);
const size = (n) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);
const val = (r, k) => r.extracted?.[k]?.value ?? null;
const check = (r, field) => r.checks.find((c) => c.field === field);
const isImage = (name) => /\.(png|jpe?g|bmp|webp)$/i.test(name);

function StatusPill({ status }) {
  const s = STATUS[status] || STATUS.unreadable;
  return <span className={`inv-status is-${s.tone}`}><i />{s.label}</span>;
}

function CheckMark({ c }) {
  if (!c) return <span className="inv-check is-na" title="Not checked">–</span>;
  const map = {
    match: ["is-ok", <Check size={13} key="i" />, "Matches"],
    mismatch: ["is-bad", <X size={13} key="i" />, "Does not match"],
    missing: ["is-warn", <HelpCircle size={13} key="i" />, "Not found on the invoice"],
    unavailable: ["is-na", <CircleSlash size={12} key="i" />, "Not available in the data"]
  };
  const [cls, icon, title] = map[c.status] || map.unavailable;
  return <span className={`inv-check ${cls}`} title={`${title}${c.note ? ` · ${c.note}` : ""}`}>{icon}</span>;
}

/* ---------------------------------------------------------------- setup */

function Setup({ job, busy, error, onStart }) {
  const masterReady = job?.status === "completed" && job.kind !== "invoices";
  const [source, setSource] = useState(masterReady ? "master" : "file");
  const [paymentFile, setPaymentFile] = useState(null);
  const [files, setFiles] = useState([]);
  const [over, setOver] = useState(false);
  const pick = useRef(null);

  const add = (list) => {
    const incoming = [...(list || [])].filter((f) => /\.(pdf|png|jpe?g|tiff?|bmp|webp)$/i.test(f.name));
    setFiles((cur) => [...cur, ...incoming.filter((f) => !cur.some((c) => c.name === f.name && c.size === f.size))]);
  };
  const ready = files.length > 0 && (source === "master" ? masterReady : !!paymentFile);

  return (
    <section className="panel inv-setup">
      <div className="inv-steps">
        <div className="inv-step">
          <div className="inv-step-head"><span className="inv-step-num">1</span><div><b>Payment data</b><small>What each invoice is checked against</small></div></div>
          <div className="seg" role="tablist" aria-label="Payment data source">
            <button type="button" role="tab" aria-selected={source === "master"} className={source === "master" ? "is-active" : ""} onClick={() => setSource("master")}>
              <Database size={14} /> Master database
            </button>
            <button type="button" role="tab" aria-selected={source === "file"} className={source === "file" ? "is-active" : ""} onClick={() => setSource("file")}>
              <UploadCloud size={14} /> Upload payment file
            </button>
          </div>
          {source === "master" ? (
            masterReady ? (
              <div className="inv-source is-ready">
                <Check size={15} />
                <span>Latest derivation run · {job.metrics?.output_rows?.toLocaleString() ?? "—"} rows · finished {job.finished_at?.replace("T", " ")}
                  <small>Vendor, amount and the vendor master's bank details are compared.</small></span>
              </div>
            ) : (
              <div className="inv-source">
                <AlertTriangle size={15} />
                <span>No completed derivation run yet. Run the T-number &amp; Site ID derivation first, or upload a payment file.</span>
              </div>
            )
          ) : (
            <label className="inv-source is-file">
              <FileText size={15} />
              <span>
                <b>{paymentFile ? paymentFile.name : "Choose a payment file"}</b>
                <small>XLSX / XLS / CSV with an Invoice Number column; vendor, amount and bank columns are used when present. The downloaded master workbook works.</small>
              </span>
              <input type="file" accept={DATA_ACCEPT} onChange={(e) => setPaymentFile(e.target.files[0] || null)} />
              <em>Browse</em>
            </label>
          )}
        </div>

        <div className="inv-step">
          <div className="inv-step-head"><span className="inv-step-num">2</span><div><b>Invoices</b><small>PDF or scanned images; several at once</small></div></div>
          <div
            className={`dropzone inv-drop ${over ? "is-over" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files); }}
          >
            <input ref={pick} type="file" hidden multiple accept={INVOICE_ACCEPT} onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
            <div className="cloud"><ScanText size={22} /></div>
            <div className="drop-copy">
              <strong>Drop invoices here</strong>
              <span>Text is read from the PDF, or with OCR for scans and photos</span>
              <small>PDF · PNG · JPG · TIFF <i>•</i> up to 50 per batch</small>
            </div>
            <button type="button" className="button button-outline" onClick={() => pick.current?.click()}>Browse files <ArrowRight size={14} /></button>
          </div>
          {files.length > 0 && (
            <div className="inv-files">
              {files.map((f, i) => (
                <span className="inv-file" key={`${f.name}-${i}`} title={f.name}>
                  {isImage(f.name) || /\.tiff?$/i.test(f.name) ? <FileImage size={14} /> : <FileText size={14} />}
                  <span>{f.name}</span><small>{size(f.size)}</small>
                  <button type="button" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}><X size={13} /></button>
                </span>
              ))}
              <button type="button" className="link-button" onClick={() => setFiles([])}>Clear</button>
            </div>
          )}
        </div>
      </div>

      {error && (
        <div className="notice is-error">
          <AlertTriangle size={15} />
          <span>{error.message}{error.details?.length > 0 && <ul className="message-list">{error.details.map((d) => <li key={d}>{d}</li>)}</ul>}</span>
        </div>
      )}

      <div className="inv-actions">
        <span className="inv-privacy"><LockKeyhole size={13} /> Documents are read on this machine; OCR runs locally and nothing is sent to an external service.</span>
        <button type="button" className="button button-primary gis-cta" disabled={!ready || busy}
          onClick={() => onStart({ invoices: files, paymentFile: source === "file" ? paymentFile : null, jobId: source === "master" ? job?.job_id : null })}>
          {busy ? <Loader2 size={15} className="spin" /> : <ShieldAlert size={15} />}
          Validate {files.length || ""} invoice{files.length === 1 ? "" : "s"}
        </button>
      </div>
    </section>
  );
}

/* -------------------------------------------------------------- results */

function Kpis({ s }) {
  const items = [
    ["Invoices validated", s.invoices, `${money(s.invoice_total)} invoiced`, ""],
    ["Matched", s.matched, "all checks agree", "ok"],
    ["Exceptions", s.exceptions, `${s.mismatches_by_check.amount} amount · ${s.mismatches_by_check.vendor_name} vendor · ${s.mismatches_by_check.bank} bank`, "bad"],
    ["Needs review / not in data", s.review + s.not_found + s.unreadable, `${s.not_found} not in the payment data`, "warn"],
    ["Value at risk", money(s.value_at_risk), "paid above the invoice total", "bad"]
  ];
  return (
    <div className="gis-kpis inv-kpis">
      {items.map(([k, v, sub, tone]) => (
        <div key={k} className={tone ? `is-${tone}` : ""}><span>{k}</span><strong>{v}</strong><small>{sub}</small></div>
      ))}
    </div>
  );
}

function Drawer({ r, file, onClose }) {
  const [url, setUrl] = useState(null);
  useEffect(() => {
    if (!file || !(isImage(file.name) || /\.pdf$/i.test(file.name))) return setUrl(null);
    const u = URL.createObjectURL(file);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const rows = [
    ["invoice_number", "Invoice number", (c) => c?.invoice ?? val(r, "invoice_number"), (c) => c?.data],
    ["vendor_name", "Vendor name", (c) => c?.invoice ?? val(r, "vendor_name"), (c) => c?.data],
    ["amount", "Amount", (c) => money(c?.invoice ?? val(r, "amount")), (c) => money(c?.data)],
    ["bank", "Bank details", (c) => c?.invoice, (c) => c?.data]
  ];

  return (
    <div className="inv-drawer-wrap" role="dialog" aria-modal="true" aria-label={`Invoice ${r.file}`}>
      <div className="inv-backdrop" onClick={onClose} />
      <aside className="inv-drawer">
        <header>
          <div>
            <span className="insp-eyebrow"><FileText size={13} /> {r.file}</span>
            <h4>{val(r, "invoice_number") || "Invoice number not read"}</h4>
            <small>{r.method}{r.ocr_confidence != null ? ` · OCR confidence ${(r.ocr_confidence * 100).toFixed(0)}%` : ""}{r.pages ? ` · ${r.pages} page${r.pages === 1 ? "" : "s"}` : ""}</small>
          </div>
          <StatusPill status={r.status} />
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </header>

        <div className="inv-drawer-body">
          <div className="inv-doc">
            {url && /\.pdf$/i.test(file.name) && <iframe src={`${url}#toolbar=0&view=FitH`} title={`Preview of ${r.file}`} />}
            {url && isImage(file.name) && <img src={url} alt={`Invoice ${r.file}`} />}
            {!url && <div className="inv-doc-empty"><FileImage size={26} /><span>{file ? "Preview not available for this file type" : "Preview available only in the session that uploaded the file"}</span></div>}
          </div>

          <div className="inv-detail">
            {r.flags.length > 0 && (
              <ul className="inv-flags">
                {r.flags.map((f) => <li key={f}><AlertTriangle size={14} /><span>{f}</span></li>)}
              </ul>
            )}

            <h5>Invoice vs payment data</h5>
            <table className="inv-compare">
              <thead><tr><th>Field</th><th>On invoice</th><th>In data</th><th aria-label="Result" /></tr></thead>
              <tbody>
                {rows.map(([field, label, inv, data]) => {
                  const c = check(r, field);
                  return (
                    <tr key={field} className={c?.status === "mismatch" ? "is-bad" : ""}>
                      <th>{label}</th>
                      <td>{inv(c) ?? <em>not read</em>}</td>
                      <td>{data(c) ?? <em>—</em>}</td>
                      <td><CheckMark c={c} />{c?.note && <small>{c.note}</small>}</td>
                    </tr>
                  );
                })}
                {r.difference != null && (
                  <tr><th>Difference</th><td colSpan={3} className={Math.abs(r.difference) > 1 ? "inv-diff is-bad" : "inv-diff"}>{signed(r.difference)} paid vs invoiced</td></tr>
                )}
              </tbody>
            </table>

            {val(r, "invoice_date") && <p className="bench-note">Invoice date on the document: {val(r, "invoice_date")}</p>}

            <h5>Line items in the data ({r.line_items.length})</h5>
            {r.line_items.length === 0 ? (
              <p className="gis-muted">No line items carry this invoice number.</p>
            ) : (
              <div className="table-scroll inv-lines">
                <table className="results-table">
                  <thead><tr><th>Row</th><th>Vendor</th><th>Paid on</th><th>Site</th><th className="num">Amount</th></tr></thead>
                  <tbody>
                    {r.line_items.map((l) => (
                      <tr key={l.row}><td>{l.row}</td><td>{l.vendor_name}</td><td>{l.payment_date}</td><td>{l.site_id || l.vendor_site_code}</td><td className="num">{money(l.amount)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <details className="inv-evidence">
              <summary>Where each value was read</summary>
              <ul>
                {Object.entries(r.extracted || {}).filter(([, v]) => v).map(([k, v]) => (
                  <li key={k}><b>{k.replace(/_/g, " ")}</b> <span>“{v.evidence || "—"}”</span>{v.method !== "label" && <em> ({v.method})</em>}</li>
                ))}
              </ul>
              {r.warnings?.length > 0 && <p className="bench-note">{r.warnings.join(" ")}</p>}
            </details>
          </div>
        </div>
      </aside>
    </div>
  );
}

function Results({ jobId, data, files, onReset }) {
  const [filter, setFilter] = useState(data.summary.exceptions ? "exception" : "all");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(null);
  const [dlError, setDlError] = useState("");
  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f, f === "all" ? data.results.length : data.results.filter((r) => r.status === f).length])), [data]);
  const rows = useMemo(() => {
    const t = q.trim().toLowerCase();
    return data.results.filter((r) => (filter === "all" || r.status === filter) &&
      (!t || [r.file, val(r, "invoice_number"), val(r, "vendor_name")].some((v) => String(v || "").toLowerCase().includes(t))));
  }, [data, filter, q]);
  const current = open == null ? null : data.results.find((r) => r.id === open);

  return (
    <>
      <Kpis s={data.summary} />
      <section className="panel inv-results">
        <div className="inv-toolbar">
          <div className="filter-chips">
            {FILTERS.filter((f) => f === "all" || counts[f] > 0).map((f) => (
              <button key={f} type="button" className={`chip ${filter === f ? "is-active" : ""}`} onClick={() => setFilter(f)}>
                {f === "all" ? "All" : STATUS[f].label} <span className="chip-count">{counts[f]}</span>
              </button>
            ))}
          </div>
          <div className="search-box">
            <Search size={15} />
            <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="File, invoice number or vendor" aria-label="Search invoices" />
          </div>
          <button type="button" className="button button-outline" onClick={() => downloadOutput(jobId, "invoices").catch((e) => setDlError(e.message))}>
            <Download size={14} /> Report
          </button>
          <button type="button" className="button button-outline" onClick={onReset}><RefreshCw size={14} /> New batch</button>
        </div>
        {dlError && <div className="notice is-error"><span>{dlError}</span></div>}
        <p className="inv-source-line">Checked against <b>{data.summary.data_source}</b> · {data.summary.data_rows.toLocaleString()} rows, {data.summary.data_invoices.toLocaleString()} invoice numbers{!data.summary.data_has_bank_details && " · no bank columns, so bank details were not compared"}</p>

        <div className="table-scroll inv-table">
          <table className="results-table">
            <thead>
              <tr>
                <th>Status</th><th>Invoice</th><th>Vendor on invoice</th><th className="num">Invoice total</th>
                <th className="num">Paid (data)</th><th className="num">Difference</th>
                {CHECKS.map(([k, l]) => <th key={k} className="center">{l}</th>)}
                <th>Finding</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} onClick={() => setOpen(r.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setOpen(r.id)} className={`is-clickable is-${r.status}`}>
                  <td><StatusPill status={r.status} /></td>
                  <td><b>{val(r, "invoice_number") || <em className="muted-em">not read</em>}</b><small className="cell-sub">{r.file}</small></td>
                  <td className="wrap">{val(r, "vendor_name") || "—"}</td>
                  <td className="num">{money(val(r, "amount"))}</td>
                  <td className="num">{money(r.data_amount)}</td>
                  <td className={`num ${r.difference && Math.abs(r.difference) > 1 ? "is-diff" : ""}`}>{signed(r.difference)}</td>
                  {CHECKS.map(([k]) => <td key={k} className="center"><CheckMark c={check(r, k)} /></td>)}
                  <td className="wrap finding">{r.flags[0] || (r.status === "matched" ? "Invoice agrees with the payment data" : "—")}{r.flags.length > 1 && <small className="cell-sub">+{r.flags.length - 1} more</small>}</td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={10} className="empty-row">No invoices in this view.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
      {current && <Drawer r={current} file={files[current.id]} onClose={() => setOpen(null)} />}
    </>
  );
}

/* ----------------------------------------------------------------- page */

export default function InvoiceView({ job }) {
  const [runId, setRunId] = useState(null);
  const [progress, setProgress] = useState(null);
  const [data, setData] = useState(null);
  const [files, setFiles] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const timer = useRef(null);

  useEffect(() => () => clearInterval(timer.current), []);

  const fail = (e) => {
    clearInterval(timer.current);
    setRunId(null);
    setProgress(null);
    setError(e instanceof TypeError
      ? { message: "The processing backend is not reachable. Start the FastAPI server and try again." }
      : { message: e.message, details: e.details });
  };

  const start = async (input) => {
    setBusy(true);
    setError(null);
    try {
      const res = await validateInvoices(input);
      setFiles(input.invoices);
      setRunId(res.job_id);
      setProgress({ progress: 0, detail: `Queued ${input.invoices.length} invoice(s)` });
      timer.current = setInterval(async () => {
        try {
          const j = await getJob(res.job_id);
          setProgress(j);
          if (j.status === "completed") {
            clearInterval(timer.current);
            setData(await getInvoiceResults(res.job_id));
          } else if (j.status === "failed") {
            fail(new Error(j.error || "Invoice validation failed."));
          }
        } catch (e) {
          fail(e);
        }
      }, 600);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const reset = () => {
    clearInterval(timer.current);
    setRunId(null);
    setData(null);
    setProgress(null);
  };

  if (data) return <Results jobId={runId} data={data} files={files} onReset={reset} />;
  if (runId) {
    return (
      <section className="panel inv-progress">
        <div className="inv-progress-head">
          <Loader2 size={18} className="spin" />
          <div><b>Validating invoices</b><small>{progress?.detail || "Starting…"}</small></div>
          <span className="progress-value">{progress?.progress ?? 0}%</span>
        </div>
        <div className="progress-track"><div style={{ width: `${progress?.progress ?? 0}%` }} /></div>
        <p className="bench-note">PDF text is read directly; scanned pages and images go through OCR, which takes a few seconds per page.</p>
      </section>
    );
  }
  return <Setup job={job} busy={busy} error={error} onStart={start} />;
}
