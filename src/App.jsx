import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle, AlertTriangle, ArrowRight, BarChart3, Check, CheckCircle2, ChevronRight, CircleHelp, Database,
  Download, FileCheck2, FileSpreadsheet, LayoutDashboard, ListChecks, Loader2, LockKeyhole, MapPin,
  Network, PanelLeftClose, PanelLeftOpen, Play, RadioTower, ShieldAlert, ShieldCheck, Target, UploadCloud, X
} from "lucide-react";
import { downloadOutput, getHealth, getJob, startProcessing, validateFiles } from "./api.js";
import ResultsTable from "./ResultsTable.jsx";
import GisView from "./GisView.jsx";
import InvoiceView from "./InvoiceView.jsx";
import AnalyticsView from "./AnalyticsView.jsx";
import NetworkOverview from "./inventory/NetworkOverview.jsx";
import SiteRepository from "./inventory/SiteRepository.jsx";
import DataQuality from "./inventory/DataQuality.jsx";

const PRODUCT = "KNOT";
const PRODUCT_NAME = "KPMG Network Optimization Tool";

const CANNOT = "cannot be derived";
const LAST_JOB_KEY = "nca.lastJobId";

// Backend stages (job.stage) mapped onto the four pipeline steps.
const PIPELINE = [
  ["Validate", "File types, worksheets and columns", ["validate"]],
  ["Load rules", "Approved rule configuration", ["load_rules"]],
  ["Map sites", "Network ID and Site ID rules", ["derive"]],
  ["Build outputs", "Master workbook and reports", ["build_outputs"]]
];

// Pages. `soon` entries are shown but not yet available.
const NAV = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { group: "Workflow" },
  { id: "master", label: "Master Data", icon: Database },
  { id: "gis", label: "Site Benchmark", icon: MapPin },
  { id: "invoices", label: "Invoice Validation", icon: FileCheck2 },
  { id: "analytics", label: "Cost Analytics", icon: BarChart3, soon: true },
  { group: "Network Inventory" },
  { id: "network", label: "Network Overview", icon: Network },
  { id: "sites", label: "Site Repository", icon: RadioTower },
  { id: "quality", label: "Data Quality", icon: ShieldAlert }
];

const PAGES = {
  overview: ["Overview", "Network cost assurance and optimisation workspace."],
  master: ["Master Data", "Map every payment to its network site and generate the consolidated master data."],
  gis: ["Site Benchmark", "Compare each site's rental and electricity cost with the sites around it and size the savings. Built on the master data."],
  invoices: ["Invoice Validation", "Read invoices and check invoice number, vendor, amount and bank details against payment data."],
  network: ["Network Overview", "Sites, technologies and equipment held in the network inventory."],
  sites: ["Site Repository", "Search the sites of the network inventory and open a site for its location, equipment and source."],
  quality: ["Data Quality", "Open import issues, unverified records, corrected coordinates and the limits of the source data."]
};

const HELP = {
  overview: ["Start with Master Data: payment data plus network data builds the consolidated master data.", "Then benchmark sites on the map, or validate invoices against the payments."],
  master: ["Add the payment data and the network data (site register and site locations). Supporting documents are optional.", "Each file's content is recognised automatically, whatever its name or layout.", "Validate, then run. Download the master workbook and reports when the run completes.", "Data analytics (top of the page) analyses any file you add: breakdowns, red flags and your own checks on any columns."],
  gis: ["Site benchmarking uses the latest master data run, which links each payment to its network site.", "Select a site to compare it with every site within the chosen radius."],
  invoices: ["Choose the payment data: the latest master data or uploaded payment data.", "Add invoices (PDF or scans). Use View to open any invoice, or open a result to see it beside the comparison."],
  network: ["Figures are counted from the inventory database each time the page opens.", "An equipment type with no records has no source data yet; it does not mean the network has none."],
  sites: ["Search by Site ID or site name, or narrow the list with the filters.", "Select a site for its details, map position and equipment. Choose an infrastructure category, then an asset.", "A value shown as not available was not stated in the source."],
  quality: ["Issues needing a decision are source rows that were held or values that were left out.", "Notices record a rule that was applied, such as exchanged coordinates. No decision is pending on them."]
};

// What the backend recognised each file as, in generic terms.
const ROLE_LABELS = {
  source: "Payment data", bts: "Site register", ops: "Site locations", latest_payment: "Supporting payments"
};

const prettySize = (n) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);
const fmt = (n) => (typeof n === "number" ? n.toLocaleString() : "—");
const pct = (n) => (typeof n === "number" ? `${n}%` : "—");

/* ------------------------------------------------------------------ brand */

function KnotMark({ size = 30 }) {
  return (
    <svg className="knot-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#00338D" />
      {/* Two interlinked rings: the white ring passes over the blue one at the top, under it at the bottom. */}
      <circle cx="19.5" cy="16" r="6" fill="none" stroke="#7FA6FF" strokeWidth="2.4" />
      <path d="M16 20.87A6 6 0 1 1 16 11.13" fill="none" stroke="#fff" strokeWidth="2.4" />
      <path d="M16 11.13A6 6 0 0 1 18.5 16" fill="none" stroke="#00338D" strokeWidth="4.4" />
      <path d="M16 11.13A6 6 0 0 1 18.5 16" fill="none" stroke="#fff" strokeWidth="2.4" />
      <path d="M18.5 16A6 6 0 0 1 16 20.87" fill="none" stroke="#fff" strokeWidth="2.4" />
    </svg>
  );
}

/* ------------------------------------------------------------ primitives */

function PageHeader({ view, children }) {
  const [title, sub] = PAGES[view];
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        <p>{sub}</p>
      </div>
      {children && <div className="page-actions">{children}</div>}
    </div>
  );
}

function Badge({ tone = "neutral", dot, children }) {
  return <span className={`badge is-${tone}`}>{dot && <i />}{children}</span>;
}

function Kpi({ label, value, sub, tone }) {
  return (
    <div className={`kpi ${tone ? `is-${tone}` : ""}`}>
      <span>{label}</span>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
    </div>
  );
}

function Messages({ kind, title, items = [] }) {
  return (
    <div className={`notice ${kind === "error" ? "is-error" : ""}`}>
      {kind === "error" ? <AlertCircle size={15} /> : <AlertTriangle size={15} />}
      <span>
        <b>{title}</b>
        {items.length > 0 && <ul className="message-list">{items.map((m, i) => <li key={i}>{m}</li>)}</ul>}
      </span>
    </div>
  );
}

function UploadCard({ title, subtitle, multiple, files, onChange, tag, required, describe }) {
  const ref = useRef(null);
  const [over, setOver] = useState(false);
  const add = (list) => {
    const incoming = Array.from(list || []);
    if (incoming.length) onChange(multiple ? [...files, ...incoming] : [incoming[0]]);
  };
  return (
    <div className="upload">
      <div className="upload-head">
        <div>
          <h3>{title}</h3>
          <p>{subtitle}</p>
        </div>
        <Badge tone={required ? "brand" : "neutral"}>{tag}</Badge>
      </div>
      <div
        className={`drop ${over ? "is-over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files); }}
        onClick={() => ref.current?.click()}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && ref.current?.click()}
      >
        <input ref={ref} type="file" hidden multiple={multiple} accept=".xlsx,.xlsb,.xls,.csv"
          onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
        <UploadCloud size={18} />
        <span><b>Drop file{multiple ? "s" : ""} here</b> or <u>browse</u></span>
        <small>XLSX, XLSB, XLS or CSV · up to 200 MB</small>
      </div>
      {files.length > 0 && (
        <ul className="file-list">
          {files.map((f, i) => {
            const info = describe(f.name);
            return (
              <li key={`${f.name}-${i}`}>
                <FileSpreadsheet size={15} />
                <span className="file-name" title={f.name}>
                  {f.name}
                  <small>{prettySize(f.size)}{info.role ? ` · ${info.role}` : ""}</small>
                </span>
                {info.status && <Badge tone={info.status[0]}>{info.status[1]}</Badge>}
                <button type="button" className="icon-btn ghost" aria-label={`Remove ${f.name}`}
                  onClick={() => onChange(files.filter((_, j) => i !== j))}><X size={14} /></button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

// What the validated inputs cover. Site benchmarking needs all three: payments, the site register that maps
// payments to network sites, and site locations to place the sites on the map.
function Coverage({ validation, hasFiles }) {
  if (!hasFiles) return null;
  const ds = validation?.supporting_datasets || {};
  const items = [
    ["Payment data", validation ? validation.source_rows != null && validation.valid !== false : null],
    ["Site register", validation ? (ds.bts || 0) > 0 : null],
    ["Site locations", validation ? (ds.ops || 0) > 0 : null]
  ];
  const ready = validation && items.every(([, ok]) => ok);
  return (
    <div className="coverage">
      <span className="coverage-title">Coverage</span>
      {items.map(([label, ok]) => (
        <span key={label} className={`coverage-item ${ok === null ? "" : ok ? "is-ok" : "is-missing"}`}>
          {ok === null ? <i /> : ok ? <Check size={12} /> : <X size={12} />} {label}
        </span>
      ))}
      <span className="coverage-note">
        {!validation ? "Validate to confirm what each file contains."
          : ready ? "Ready for site mapping and site benchmarking."
            : "Site benchmarking needs all three. Add the missing network data."}
      </span>
    </div>
  );
}

/* ------------------------------------------------------------- overview */

function Overview({ job, metrics, go }) {
  const completed = job?.status === "completed";
  const running = job && (job.status === "queued" || job.status === "running");
  const masterState = completed
    ? ["ok", `Completed · ${fmt(metrics?.input_rows)} records`]
    : running ? ["brand", `Running · ${job.progress}%`] : job?.status === "failed" ? ["bad", "Last run failed"] : ["neutral", "Not started"];

  const steps = [
    { id: "master", n: "01", icon: Database, title: "Build master data", desc: "Map payments to network sites from payment, network and supporting data.", state: masterState, cta: completed ? "View results" : "Start" },
    { id: "gis", n: "02", icon: MapPin, title: "Benchmark sites", desc: "Compare rental and electricity cost with neighbouring sites.", state: completed ? ["ok", "Ready"] : ["neutral", "Needs master data"], cta: "Open map" },
    { id: "invoices", n: "03", icon: ShieldCheck, title: "Validate invoices", desc: "Check invoices against payments; flag vendor, amount and bank mismatches.", state: ["ok", "Ready"], cta: "Validate" },
    { id: null, n: "04", icon: Target, title: "Optimise", desc: "Recover leakage and reduce recurring site cost.", state: ["neutral", "Coming soon"] }
  ];

  return (
    <>
      <PageHeader view="overview">
        <button type="button" className="button button-primary" onClick={() => go("master")}><Play size={14} /> New run</button>
      </PageHeader>

      <section className="card">
        <div className="card-head"><div><h2>Workflow</h2><p>From raw payment data to verified savings.</p></div></div>
        <div className="flow">
          {steps.map((s) => (
            <button key={s.n} type="button" className={`flow-step ${s.id ? "" : "is-disabled"}`} disabled={!s.id} onClick={() => s.id && go(s.id)}>
              <div className="flow-top">
                <span className="flow-icon"><s.icon size={16} /></span>
                <span className="flow-n">{s.n}</span>
              </div>
              <b>{s.title}</b>
              <p>{s.desc}</p>
              <div className="flow-foot">
                <Badge tone={s.state[0]} dot>{s.state[1]}</Badge>
                {s.cta && <span className="flow-cta">{s.cta} <ArrowRight size={13} /></span>}
              </div>
            </button>
          ))}
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <div><h2>Latest master data run</h2><p>{completed ? `Finished ${job.finished_at?.replace("T", " ")}` : "Results of the most recent master data run appear here."}</p></div>
          {completed && <button type="button" className="button button-outline" onClick={() => go("master")}>Open <ArrowRight size={14} /></button>}
        </div>
        {completed ? (
          <div className="kpi-row">
            <Kpi label="Records processed" value={fmt(metrics.input_rows)} sub={`${fmt(metrics.output_rows)} in master output`} />
            <Kpi label="Network IDs mapped" value={pct(metrics.tnumber_match_rate_pct)} sub={`${fmt(metrics.tnumber_derived)} records`} tone="ok" />
            <Kpi label="Site IDs mapped" value={pct(metrics.site_id_match_rate_pct)} sub={`${fmt(metrics.site_id_derived)} records`} tone="ok" />
            <Kpi label="Flagged for review" value={fmt(metrics.conflicting_records)} sub="conflicting mappings" tone="warn" />
          </div>
        ) : (
          <div className="empty-state">
            <span className="empty-icon"><Database size={20} /></span>
            <b>{running ? `Run in progress · ${job.progress}%` : "No master data yet"}</b>
            <p>Upload the payment data and network data to build the master data.</p>
            <button type="button" className="button button-primary" onClick={() => go("master")}>Go to Master Data <ArrowRight size={14} /></button>
          </div>
        )}
      </section>
    </>
  );
}

/* ---------------------------------------------------------------- app */

export default function App() {
  const [source, setSource] = useState([]); // payment data
  const [network, setNetwork] = useState([]); // network data: site register and site locations
  const [support, setSupport] = useState([]); // other supporting documents
  // Network and supporting files go to the backend together; it recognises each one from its content.
  const reference = [...network, ...support];
  const [collapsed, setCollapsed] = useState(false);
  const [format, setFormat] = useState("xlsx");
  const [strict, setStrict] = useState(false);
  const [notice, setNotice] = useState("");
  // The page lives in the URL hash (#/master), so pages can be bookmarked and the back button works.
  const fromHash = () => {
    const id = window.location.hash.replace(/^#\/?/, "");
    return PAGES[id] ? id : "overview";
  };
  const [view, setView] = useState(fromHash);
  const [invoicesOpened, setInvoicesOpened] = useState(false);
  // The site open in the Site Repository; Data Quality can open a site there.
  const [inventorySite, setInventorySite] = useState(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [apiOnline, setApiOnline] = useState(null);
  const [validation, setValidation] = useState(null);
  const [requestError, setRequestError] = useState(null);
  const [busy, setBusy] = useState("");
  const [job, setJob] = useState(null);
  // Master Data has two modes on the same files: build the master data, or analyse the data as it is.
  const [mode, setMode] = useState("build");
  const [analysis, setAnalysis] = useState(null);
  const pollRef = useRef(null);

  const running = job && (job.status === "queued" || job.status === "running");
  const completed = job?.status === "completed";
  const failed = job?.status === "failed";
  const metrics = completed ? job.metrics : null;

  useEffect(() => {
    if (view === "invoices") setInvoicesOpened(true);
    setHelpOpen(false);
    if (fromHash() !== view) window.location.hash = `/${view}`;
  }, [view]);

  useEffect(() => {
    const onHash = () => setView(fromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const checkHealth = () => getHealth().then(() => setApiOnline(true)).catch(() => setApiOnline(false));

  useEffect(() => {
    checkHealth();
    // Reconnect to the latest run (kept in backend memory for a limited time) after a page refresh.
    const last = sessionStorage.getItem(LAST_JOB_KEY);
    if (last) {
      getJob(last)
        .then((j) => {
          setJob(j);
          if (j.validation) setValidation(j.validation);
          if (j.status === "queued" || j.status === "running") poll(j.job_id);
        })
        .catch(() => sessionStorage.removeItem(LAST_JOB_KEY));
    }
    return () => clearInterval(pollRef.current);
  }, []);

  // Any change to the selected files invalidates earlier validation and results.
  const changeFiles = (setter) => (files) => {
    setter(files);
    setAnalysis(null);
    setValidation(null);
    setRequestError(null);
    if (!running) setJob(null);
  };

  const reset = () => {
    clearInterval(pollRef.current);
    setAnalysis(null);
    setValidation(null);
    setRequestError(null);
    setJob(null);
    setNotice("");
  };

  const localCheck = () => {
    // Payment data and network data are both needed: the network data maps payments to sites, which site
    // benchmarking depends on. Supporting documents are optional.
    if (!source.length) return "Add the payment data first.";
    if (!network.length) return "Add the network data: it maps each payment to its network site and is needed for site benchmarking.";
    return "";
  };

  const failRequest = (err) => {
    if (err instanceof TypeError) {
      setApiOnline(false);
      setRequestError({ message: "The processing backend is not reachable. Start the backend service and try again.", details: [] });
    } else {
      setRequestError({ message: err.message, details: err.details || [] });
    }
  };

  const validate = async () => {
    const problem = localCheck();
    if (problem) return setNotice(problem);
    setNotice("");
    setRequestError(null);
    setBusy("validate");
    try {
      const res = await validateFiles({ source, support: reference });
      setApiOnline(true);
      setValidation(res);
    } catch (err) {
      failRequest(err);
    } finally {
      setBusy("");
    }
  };

  const poll = (jobId) => {
    clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const j = await getJob(jobId);
        setJob(j);
        if (j.status === "completed" || j.status === "failed") {
          clearInterval(pollRef.current);
          if (j.validation) setValidation(j.validation);
        }
      } catch (err) {
        clearInterval(pollRef.current);
        failRequest(err);
      }
    }, 700);
  };

  const run = async () => {
    const problem = localCheck();
    if (problem) return setNotice(problem);
    setNotice("");
    setRequestError(null);
    setBusy("process");
    try {
      const res = await startProcessing({ source, support: reference }, { strict_matching: strict, output_format: format });
      setApiOnline(true);
      setJob({ job_id: res.job_id, status: res.status, stage: "queued", progress: 0 });
      sessionStorage.setItem(LAST_JOB_KEY, res.job_id);
      poll(res.job_id);
    } catch (err) {
      failRequest(err);
    } finally {
      setBusy("");
    }
  };

  const download = async (kind) => {
    try {
      await downloadOutput(job.job_id, kind);
    } catch (err) {
      failRequest(err);
    }
  };

  // Role and status the backend detected for each uploaded file (after validation).
  const describe = (name) => {
    const info = validation?.files?.find((f) => f.name === name);
    if (!info) return {};
    const role = info.role ? info.role.split(", ").map((r) => ROLE_LABELS[r] || r).join(", ") : null;
    const status = { ok: ["ok", "Recognised"], ignored: ["warn", "Not used"], error: ["bad", "Error"] }[info.status];
    return { role, status };
  };

  const stageState = (i) => {
    if (!job) return "pending";
    if (completed) return "done";
    const current = PIPELINE.findIndex(([, , stages]) => stages.includes(job.stage));
    if (failed) return i < Math.max(current, 0) ? "done" : i === Math.max(current, 0) ? "failed" : "pending";
    if (current < 0) return "pending";
    return i < current ? "done" : i === current ? "active" : "pending";
  };

  const runStatus = completed ? ["ok", "Completed"] : failed ? ["bad", "Failed"] : running ? ["brand", "Processing"]
    : validation?.valid ? ["ok", "Validated"] : ["neutral", "Awaiting input"];
  const confirmations = (job?.validation?.rules || validation?.rules)?.requires_confirmation || [];

  const go = (target) => {
    setView(target);
    window.scrollTo({ top: 0 });
  };

  return (
    <div className={`app ${collapsed ? "is-collapsed" : ""}`}>
      <aside className="sidebar">
        <div className="brand">
          <KnotMark />
          <div className="brand-copy">
            <b>{PRODUCT}</b>
            <span>{PRODUCT_NAME}</span>
          </div>
        </div>

        <nav className="nav" aria-label="Main">
          {NAV.map((item) => item.group ? (
            <div key={item.group} className="nav-group">{item.group}</div>
          ) : (
            <button
              key={item.id}
              type="button"
              className={`nav-link ${view === item.id ? "is-active" : ""}`}
              title={item.soon ? `${item.label} · coming soon` : item.label}
              disabled={item.soon}
              onClick={() => go(item.id)}
            >
              <item.icon size={16} /><span>{item.label}</span>
              {item.soon && <em className="nav-soon">Soon</em>}
            </button>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div className="secure-note" title="Files are processed by the local backend and held in memory only">
            <LockKeyhole size={14} />
            <span><b>Local processing</b><small>Data stays on this machine</small></span>
          </div>
          <button type="button" className="collapse-btn" onClick={() => setCollapsed(!collapsed)} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
            {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
            <span>Collapse</span>
          </button>
        </div>
      </aside>

      <div className="app-main">
        <header className="topbar">
          <div className="crumb">
            <span>{PRODUCT}</span><ChevronRight size={13} /><strong>{PAGES[view]?.[0]}</strong>
          </div>
          <div className="top-actions">
            <span className={`env-pill ${apiOnline === false ? "is-offline" : apiOnline ? "is-online" : ""}`}>
              <i />{apiOnline === null ? "Connecting" : apiOnline ? "Backend online" : "Backend offline"}
            </span>
            <div className="help">
              <button type="button" className="icon-btn" aria-label="Help" aria-expanded={helpOpen} onClick={() => setHelpOpen(!helpOpen)}>
                <CircleHelp size={16} />
              </button>
              {helpOpen && (
                <div className="popover" role="dialog" aria-label="Help">
                  <b>{PAGES[view]?.[0]}</b>
                  <ol>{(HELP[view] || []).map((h) => <li key={h}>{h}</li>)}</ol>
                </div>
              )}
            </div>
            <span className="avatar" title="Local session">KN</span>
          </div>
        </header>

        <main className="page">
          {view === "overview" && <Overview job={job} metrics={metrics} go={go} />}

          {view === "master" && (
            <>
              <PageHeader view="master">
                {mode === "build" && <Badge tone={runStatus[0]} dot>{runStatus[1]}</Badge>}
              </PageHeader>

              <div className="seg mode-seg" role="tablist" aria-label="Master Data mode">
                <button type="button" role="tab" aria-selected={mode === "build"} className={mode === "build" ? "is-active" : ""} onClick={() => setMode("build")}>
                  <Database size={14} /> Build master data
                </button>
                <button type="button" role="tab" aria-selected={mode === "analytics"} className={mode === "analytics" ? "is-active" : ""} onClick={() => setMode("analytics")}>
                  <BarChart3 size={14} /> Data analytics
                </button>
              </div>

              <section className="card">
                <div className="card-head">
                  <div><h2>Inputs</h2><p>Each file's content is recognised automatically, whatever its name or layout.</p></div>
                  {(source.length > 0 || reference.length > 0) && (
                    <button type="button" className="button button-ghost" onClick={() => { setSource([]); setNetwork([]); setSupport([]); reset(); }}>Clear all</button>
                  )}
                </div>
                <div className="upload-grid is-three">
                  <UploadCard
                    title="Payment Data"
                    subtitle="The payments to analyse. Every record is kept in the master data."
                    multiple={false}
                    files={source}
                    onChange={changeFiles(setSource)}
                    tag="Required"
                    required
                    describe={describe}
                  />
                  <UploadCard
                    title="Network Data"
                    subtitle="Site register and site locations. Maps each payment to its network site."
                    multiple
                    files={network}
                    onChange={changeFiles(setNetwork)}
                    tag="Required"
                    required
                    describe={describe}
                  />
                  <UploadCard
                    title="Supporting Documents"
                    subtitle="Any additional reference data that improves site mapping."
                    multiple
                    files={support}
                    onChange={changeFiles(setSupport)}
                    tag="Optional"
                    describe={describe}
                  />
                </div>
                {mode === "build" && <Coverage validation={validation} hasFiles={source.length > 0 || reference.length > 0} />}

                {mode === "build" && <div className="runbar">
                  <div className="run-options">
                    <label className="field">
                      <span>Report format</span>
                      <select value={format} onChange={(e) => setFormat(e.target.value)}>
                        <option value="xlsx">Excel (.xlsx)</option>
                        <option value="csv">CSV (.csv)</option>
                      </select>
                    </label>
                    <label className="toggle" title="Withhold a value when rules give conflicting or ambiguous results">
                      <input type="checkbox" checked={strict} onChange={(e) => setStrict(e.target.checked)} />
                      <span className="toggle-ui" />
                      <span>Strict matching</span>
                    </label>
                    <span className="run-note"><Check size={13} /> All payment records retained</span>
                  </div>
                  <div className="run-actions">
                    {validation && (
                      <span className={`run-validation ${validation.valid ? "is-ok" : "is-bad"}`}>
                        {validation.valid ? <><CheckCircle2 size={14} /> {fmt(validation.source_rows)} rows ready</> : <><AlertCircle size={14} /> {validation.errors.length} issue(s)</>}
                      </span>
                    )}
                    <button type="button" className="button button-outline" onClick={validate} disabled={!!busy || running}>
                      {busy === "validate" ? <Loader2 size={14} className="spin" /> : <FileCheck2 size={14} />} Validate
                    </button>
                    <button type="button" className="button button-primary" onClick={run} disabled={!!busy || running}>
                      {running || busy === "process" ? <Loader2 size={14} className="spin" /> : <Play size={14} />}
                      {running ? "Processing…" : "Build master data"}
                    </button>
                  </div>
                </div>}
              </section>

              {mode === "analytics" && <AnalyticsView files={[...source, ...reference]} analysis={analysis} setAnalysis={setAnalysis} />}

              {mode === "build" && <>
              {notice && (
                <div className="notice"><AlertCircle size={15} /><span>{notice}</span><button type="button" onClick={() => setNotice("")} aria-label="Dismiss"><X size={14} /></button></div>
              )}
              {requestError && <Messages kind="error" title={requestError.message} items={requestError.details} />}
              {validation?.errors?.length > 0 && <Messages kind="error" title="Validation errors" items={validation.errors} />}
              {validation?.warnings?.length > 0 && <Messages kind="warn" title="Validation notes" items={validation.warnings} />}

              {job && (
                <section className="card">
                  <div className="card-head">
                    <div><h2>Processing</h2><p>{completed ? `Completed ${job.finished_at?.replace("T", " ")}` : failed ? "The run stopped. See the messages below." : "Generating the master data."}</p></div>
                    <span className="progress-value">{job.progress}%</span>
                  </div>
                  <div className="progress"><div style={{ width: `${job.progress}%` }} /></div>
                  <ol className="stepper">
                    {PIPELINE.map(([name, desc], i) => {
                      const state = stageState(i);
                      return (
                        <li key={name} className={`is-${state}`}>
                          <span className="step-dot">
                            {state === "done" ? <Check size={12} /> : state === "active" ? <Loader2 size={12} className="spin" /> : state === "failed" ? <X size={12} /> : i + 1}
                          </span>
                          <div><b>{name}</b><small>{desc}</small></div>
                        </li>
                      );
                    })}
                  </ol>
                  {failed && <Messages kind="error" title={job.error || "Processing failed."} items={job.validation?.errors || []} />}
                  {completed && (
                    <div className="downloads">
                      <span><CheckCircle2 size={15} /> Master data generated</span>
                      <div>
                        <button type="button" className="button button-primary" onClick={() => download("master")}><Download size={14} /> Master workbook</button>
                        <button type="button" className="button button-outline" onClick={() => download("mapping")}><Download size={14} /> Mapping summary</button>
                        <button type="button" className="button button-outline" onClick={() => download("exceptions")}><Download size={14} /> Exception report</button>
                      </div>
                    </div>
                  )}
                </section>
              )}

              {completed && (
                <div className="kpi-row is-card">
                  <Kpi label="Input rows" value={fmt(metrics.input_rows)} sub={`${fmt(metrics.output_rows)} in master output`} />
                  <Kpi label="Network IDs mapped" value={fmt(metrics.tnumber_derived)} sub={`${metrics.tnumber_match_rate_pct}% of records`} tone="ok" />
                  <Kpi label="Site IDs mapped" value={fmt(metrics.site_id_derived)} sub={`${metrics.site_id_match_rate_pct}% of records`} tone="ok" />
                  <Kpi label="Unresolved network IDs" value={fmt(metrics.tnumber_unresolved)} sub={`Shown as “${CANNOT}”`} tone="warn" />
                  <Kpi label="Unresolved Site IDs" value={fmt(metrics.site_id_unresolved)} sub="Left blank and flagged" tone="warn" />
                  <Kpi label="Conflicts" value={fmt(metrics.conflicting_records)} sub="Flagged for review" tone="bad" />
                </div>
              )}

              {completed && <ResultsTable jobId={job.job_id} />}

              {/* Configuration detail for analysts: collapsed so it does not dominate the page. */}
              {confirmations.length > 0 && (
                <details className="card rule-notes">
                  <summary>
                    <ListChecks size={15} /> Mapping rules awaiting business confirmation
                    <Badge tone="warn">{confirmations.length}</Badge>
                    <small>Not executed; also listed in the master workbook's rule audit.</small>
                  </summary>
                  <ul className="rule-list">
                    {confirmations.map((r) => <li key={r.rule_id}><b>{r.rule_id}</b><span>{r.reason}</span></li>)}
                  </ul>
                </details>
              )}
              </>}
            </>
          )}

          {view === "gis" && (
            <>
              <PageHeader view="gis">
                {completed && <Badge tone="ok" dot>Master data · {job.finished_at?.replace("T", " ")}</Badge>}
              </PageHeader>
              <GisView job={job} onGoToDerivation={() => go("master")} />
            </>
          )}

          {view === "network" && (
            <>
              <PageHeader view="network" />
              <NetworkOverview go={go} />
            </>
          )}

          {view === "sites" && (
            <>
              <PageHeader view="sites" />
              <SiteRepository siteId={inventorySite} onSelectSite={setInventorySite} />
            </>
          )}

          {view === "quality" && (
            <>
              <PageHeader view="quality" />
              <DataQuality onOpenSite={(id) => { setInventorySite(id); go("sites"); }} />
            </>
          )}

          {/* Kept mounted (hidden) so a running batch and its results survive switching pages. */}
          {(view === "invoices" || invoicesOpened) && (
            <div className="page-stack" hidden={view !== "invoices"}>
              <PageHeader view="invoices" />
              <InvoiceView job={job} />
            </div>
          )}
        </main>

        <footer className="footer">
          <span><b>{PRODUCT}</b> · {PRODUCT_NAME}</span>
          <span><LockKeyhole size={12} /> © 2026 KPMG · Local processing · v1.2</span>
        </footer>
      </div>
    </div>
  );
}
