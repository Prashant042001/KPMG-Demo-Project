import React, { useEffect, useRef, useState } from "react";
import { ChevronDown, Radar, SlidersHorizontal } from "lucide-react";
import {
  AlertCircle, AlertTriangle, ArrowRight, BarChart3, Boxes, Check, CheckCircle2, ChevronRight, CircleHelp, Coins, Database,
  CalendarClock, ClipboardCheck, ClipboardList, Download, FileBarChart2, FileCheck2, FileSpreadsheet, HardHat, LayoutDashboard, ListChecks, Loader2,
  LockKeyhole, MapPin, Network, PanelLeftClose, PanelLeftOpen, Play, RadioTower, ShieldAlert, Stamp, TriangleAlert, UploadCloud, UserRound, Wrench, X
} from "lucide-react";
import { downloadOutput, getHealth, getJob, startProcessing, validateFiles } from "./api.js";
import ResultsTable from "./ResultsTable.jsx";
import GisView from "./GisView.jsx";
import InvoiceView from "./InvoiceView.jsx";
import AnalyticsView from "./AnalyticsView.jsx";
import NetworkOverview from "./inventory/NetworkOverview.jsx";
import SiteRepository from "./inventory/SiteRepository.jsx";
import EquipmentRegister from "./inventory/EquipmentRegister.jsx";
import DataQuality from "./inventory/DataQuality.jsx";
import Maintenance, { MAINTENANCE_PAGES } from "./maintenance/Maintenance.jsx";
import { useActingUser } from "./maintenance/maintenanceApi.js";
import CostLanding from "./workspace/CostLanding.jsx";
import MaintenanceLanding from "./workspace/MaintenanceLanding.jsx";
import GlobalSearch from "./workspace/GlobalSearch.jsx";
import "./workspace/workspace.css";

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

// The two business workspaces. Each has a landing page (`home`) and its modules, grouped for the sub-navigation.
// The Maintenance Dashboard (mdash) keeps its page and address; it opens from the Maintenance Overview.
const WORKSPACES = [
  {
    id: "cost", label: "Telecom Cost Optimization", note: "Expenditure, benchmarks, invoices", icon: Coins, home: "overview", extra: [],
    groups: [
      { items: [{ id: "overview", label: "Overview", icon: LayoutDashboard }] },
      { label: "Cost and Analytics", items: [{ id: "gis", label: "Site Benchmark", icon: MapPin }, { id: "invoices", label: "Invoice Validation", icon: FileCheck2 }, { id: "master", label: "Master Data", icon: Database }, { id: "analytics", label: "Cost Analytics", icon: BarChart3 }] }
    ]
  },
  {
    id: "pm", label: "Preventive Maintenance", note: "Inventory, maintenance, governance", icon: Wrench, home: "mhome", extra: ["mdash"],
    groups: [
      { items: [{ id: "mhome", label: "Overview", icon: LayoutDashboard }, { id: "m360", label: "Site Maintenance 360", icon: Radar }] },
      { label: "Network Inventory", menu: true, items: [{ id: "network", label: "Network Overview", icon: Network }, { id: "sites", label: "Site Repository", icon: RadioTower }, { id: "equipment", label: "Equipment Register", icon: Boxes }, { id: "quality", label: "Data Quality", icon: ShieldAlert }] },
      { label: "Maintenance Planning", menu: true, items: [{ id: "mschedules", label: "Preventive Maintenance", icon: CalendarClock }, { id: "mchecklists", label: "Checklist Library", icon: ClipboardList }, { id: "mpolicies", label: "Maintenance Policies and Frequency Matrix", icon: SlidersHorizontal }] },
      { label: "Maintenance Execution", menu: true, items: [{ id: "mworkorders", label: "Work Orders", icon: Wrench }, { id: "minspections", label: "Inspections", icon: ClipboardCheck }, { id: "mtechs", label: "Technician Management", icon: HardHat }] },
      { label: "Maintenance Governance", menu: true, items: [{ id: "mdefects", label: "Defects", icon: TriangleAlert }, { id: "mactions", label: "Corrective Actions", icon: ListChecks }, { id: "mapprovals", label: "Approvals", icon: Stamp }, { id: "mreports", label: "Maintenance Reports", icon: FileBarChart2 }] }
    ]
  }
];
const workspaceOf = (view) => WORKSPACES.find((w) => w.extra.includes(view) || w.groups.some((g) => g.items.some((item) => item.id === view))) || WORKSPACES[0];
const ROLE_NAMES = { administrator: "Administrator", manager: "Manager", technician: "Technician" };

const PAGES = {
  overview: ["Cost Optimization Overview", "Gain visibility into telecom expenditure, identify cost inefficiencies and strengthen financial control across network operations."],
  mhome: ["Maintenance Overview", "Manage network infrastructure, plan preventive maintenance, monitor equipment health and drive operational compliance."],
  analytics: ["Cost Analytics", "Breakdowns, red flags and your own checks over the files loaded in Master Data."],
  master: ["Master Data", "Map every payment to its network site and generate the consolidated master data."],
  gis: ["Site Benchmark", "Compare each site's rental and electricity cost with the sites around it and size the savings. Built on the master data."],
  invoices: ["Invoice Validation", "Read invoices and check invoice number, vendor, amount and bank details against payment data."],
  network: ["Network Overview", "Sites, technologies and equipment held in the network inventory."],
  sites: ["Site Repository", "Search the sites of the network inventory and open a site for its location, equipment and source."],
  equipment: ["Equipment Register", "Search the equipment records of every site by type, manufacturer and region."],
  quality: ["Data Quality", "Open import issues, unverified records, possible duplicates, corrected coordinates and the limits of the source data."],
  mdash: ["Maintenance Dashboard", "Scheduled, overdue and completed maintenance, work orders, defects and approvals across the network."],
  mschedules: ["Preventive Maintenance", "The maintenance schedule by site and equipment, and the policies and frequencies it is planned from."],
  mworkorders: ["Work Orders", "Raise, assign and follow work orders from the first visit to the manager's decision."],
  minspections: ["Inspections", "Inspection runs with their checklist results. An inspection opens in its work order."],
  mchecklists: ["Checklist Library", "Reusable inspection checklists by equipment type, with versions and effective dates."],
  mdefects: ["Defects", "Defects raised from failed checks, with severity, owner, target date and closure."],
  mactions: ["Corrective Actions", "Corrective actions against defects: progress, completion evidence and verification."],
  mtechs: ["Technician Management", "Technicians with region, expertise and workload, and the managers who approve work."],
  mapprovals: ["Approvals", "Submitted work awaiting a manager's decision, and the decisions recorded."],
  mpolicies: ["Maintenance Policies and Frequency Matrix", "The maintenance policy of each equipment type and the frequencies the schedule is planned from."],
  m360: ["Site Maintenance 360", "The complete maintenance position of one site: equipment, schedule, work orders, inspections, defects, corrective actions and approvals."],
  mreports: ["Maintenance Reports", "Site maintenance reports as PDF documents, and network-wide reports on screen and as Excel."]
};

const HELP = {
  overview: ["Start with Master Data: payment data plus network data builds the consolidated master data.", "Figures come from the latest master data run and invoice validation of this session; nothing is stored between sessions.", "Operations Intelligence lists rule-based observations. Each states what was observed, its source and a suggested next step."],
  mhome: ["Figures are counted from the database each time the page opens, against the reference date shown.", "Equipment records are counted together; the number verified on site is stated beside them. The source of a record is shown in its details.", "Select a figure, alert or chart segment to open the records behind it. Quick actions depend on who is acting."],
  analytics: ["Analyses the files added in Master Data: breakdowns, red flags and your own checks on any columns.", "Cost trend and savings analytics are not available yet."],
  master: ["Add the payment data and the network data (site register and site locations). Supporting documents are optional.", "Each file's content is recognised automatically, whatever its name or layout.", "Validate, then run. Download the master workbook and reports when the run completes.", "Data analytics (top of the page) analyses any file you add: breakdowns, red flags and your own checks on any columns."],
  gis: ["Site benchmarking uses the latest master data run, which links each payment to its network site.", "Select a site to compare it with every site within the chosen radius."],
  invoices: ["Choose the payment data: the latest master data or uploaded payment data.", "Add invoices (PDF or scans). Use View to open any invoice, or open a result to see it beside the comparison."],
  network: ["Figures are counted from the inventory database each time the page opens.", "Select a bar to open the sites or equipment behind it, or a point on the map to open the site.", "An equipment type with no records has no source data yet; it does not mean the network has none."],
  sites: ["Search by Site ID or site name, narrow the list with the filters, or sort it by a column heading. Switch to Map to see the matching sites.", "Select a site for its details, map position and equipment. Choose an infrastructure category, then an asset.", "A value shown as not stated was not supplied in the source."],
  equipment: ["Every equipment record of the inventory in one list. Search, filter by category, type, manufacturer or region, or sort by a column heading.", "Select an asset for its details, or its Site ID to open the site.", "Only equipment the source describes is listed. A value shown as not stated was not supplied and is not filled in."],
  quality: ["Issues needing a decision are source rows that were held or values that were left out.", "Notices record a rule that was applied, such as exchanged coordinates. No decision is pending on them.", "Possible duplicates are listed for review. Nothing is merged automatically."],
  mdash: ["Figures are counted from the database each time the page opens, against the reference date shown.", "Select a bar or a row to open the records behind it.", "The line under the figures states what they are counted from."],
  mschedules: ["Filter the schedule by timing, status, region or equipment type. Select a schedule to raise its work order, change it or cancel it.", "Work orders are generated automatically only for equipment types with an approved policy.", "Choose who is acting at the top of the page; a manager plans and raises work."],
  mworkorders: ["Select a work order to open it. The buttons shown are the actions open to the acting user in the current status.", "A technician starts assigned work, completes the checklist, raises defects and submits. A manager assigns and decides.", "Every change is kept in the history of the work order."],
  minspections: ["Each row is one inspection with its pass, fail and not-applicable counts.", "Select a row to open the work order, where every result is shown."],
  mchecklists: ["Select a checklist to see its checks. A checklist is reference content, not a record of an inspection.", "An administrator adds checks, or starts a new version with an effective date. Recorded inspections stay on the version they used."],
  mdefects: ["Select a defect to add a corrective action, update its status or upload closure evidence.", "Closing a defect needs a closure note."],
  mactions: ["Record progress or completion on an action; a manager verifies completed work.", "An action is overdue when its target date is before the reference date and it is not completed."],
  mtechs: ["Select a technician for the workload, recent work orders and assignment history.", "An administrator adds technicians and changes region, expertise or status."],
  mapprovals: ["Pending approvals are shown first. Select one to open the work order and record the decision.", "Returning or rejecting needs a reason. Returned work goes back to the technician."],
  mpolicies: ["Each equipment type has one maintenance policy: what is done and how often.", "A manager approves or changes a policy. Work orders are generated automatically only under an approved policy.", "A policy is reference content, not a record that maintenance was carried out."],
  m360: ["Search for a site by Site ID or name. Every figure on the page is counted for that site only.", "Select a work order or an equipment record to open it, or a button to open the list for the site.", "Generate site maintenance PDF opens the report configuration for this site."],
  mreports: ["Site report: select the site, the report type and the period. The preview shows what the PDF will hold.", "Generate PDF opens the configuration for review; the document is produced only when you confirm.", "Last Maintenance Report covers the latest recorded activity of the site, not its history.", "Network reports: choose a report and, if needed, a region, then Download Excel."]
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
  // Filters one inventory page hands to another (a bar of the overview opens the list behind it).
  const [inventoryPreset, setInventoryPreset] = useState(null);
  // Maintenance Management: the open work order and defect, and filters one page hands to another.
  const [maintenance, setMaintenance] = useState({ preset: null, workOrderId: null, defectId: null, site360: null });
  const [menu, setMenu] = useState(null);
  useEffect(() => {
    if (!menu) return undefined;
    const close = (e) => (e.type === "keydown" ? e.key === "Escape" : !e.target.closest(".ws-menu")) && setMenu(null);
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", close);
    };
  }, [menu]);
  // Summary of the latest invoice validation of this session, for the cost overview.
  const [invoiceSummary, setInvoiceSummary] = useState(null);
  const actingUser = useActingUser();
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
  // Network Inventory: open one site, or a list filtered to what was selected on another inventory page.
  const openInventorySite = (id) => {
    setInventorySite(id);
    go("sites");
  };
  const openInventory = (page, filters) => {
    setInventorySite(null);
    setInventoryPreset({ page, filters });
    go(page);
  };
  // Links between maintenance records and back to the inventory. Used by both modules.
  const maintenanceNav = {
    go: (page, filters) => {
      // Site Maintenance 360 keeps its site while other pages are visited; a site handed to it replaces it.
      const site = page === "m360" && filters?.siteId;
      setMaintenance((s) => ({ preset: filters && !site ? { page, filters } : null, workOrderId: null, defectId: null, site360: site ? Number(site) : s.site360 }));
      go(page);
    },
    openWorkOrder: (id) => {
      setMaintenance((s) => ({ ...s, preset: null, workOrderId: id }));
      go("mworkorders");
    },
    openDefect: (id) => {
      setMaintenance((s) => ({ ...s, preset: null, defectId: id }));
      go("mdefects");
    },
    openSite: openInventorySite,
    openAsset: (id) => openInventory("equipment", { assetId: id }),
    inventory: openInventory
  };
  // Open any page by its id, clearing whatever record was open there.
  const openPage = (id) => {
    if (MAINTENANCE_PAGES.includes(id)) return maintenanceNav.go(id);
    if (id === "sites") setInventorySite(null);
    return go(id);
  };
  maintenanceNav.page = openPage;
  const workspace = workspaceOf(view);
  const analyticsFiles = [...source, ...reference];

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

        <nav className="ws-nav" aria-label="Workspaces">
          <div className="ws-nav-label">Workspaces</div>
          {WORKSPACES.map((w) => (
            <button key={w.id} type="button" className={`ws-tab ${w.id === "pm" ? "is-pm" : ""} ${workspace.id === w.id ? "is-active" : ""}`}
              aria-current={workspace.id === w.id ? "page" : undefined} title={w.label} onClick={() => openPage(w.home)}>
              <span className="ws-tab-icon"><w.icon size={17} /></span>
              <span className="ws-tab-copy"><b>{w.label}</b><small>{w.note}</small></span>
            </button>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div className="ws-user" title="Chosen in the Preventive Maintenance workspace. A selector for the demonstration, not a sign-in.">
            <UserRound size={15} />
            <span><b>{actingUser ? actingUser.name : "Viewing only"}</b><small>{actingUser ? `Acting as ${ROLE_NAMES[actingUser.role] || actingUser.role}` : "No acting user selected"}</small></span>
          </div>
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
            <span>{PRODUCT}</span><ChevronRight size={13} />
            {view === workspace.home ? <strong>{workspace.label}</strong> : (
              <><button type="button" onClick={() => openPage(workspace.home)}>{workspace.label}</button><ChevronRight size={13} /><strong>{PAGES[view]?.[0]}</strong></>
            )}
          </div>
          <GlobalSearch nav={maintenanceNav} job={job} go={go} />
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

        <nav className={`ws-subnav ${workspace.id === "pm" ? "is-pm" : ""}`} aria-label={`${workspace.label} modules`}>
          {workspace.groups.map((group, i) => {
            const link = ({ id, label, icon: Icon }, cls) => {
              const active = view === id || (id === workspace.home && workspace.extra.includes(view));
              return (
                <button key={id} type="button" role={cls === "ws-menu-item" ? "menuitem" : undefined} className={`${cls} ${active ? "is-active" : ""}`} aria-current={active ? "page" : undefined}
                  onClick={() => { setMenu(null); openPage(id); }}>
                  <Icon size={14} />{label}
                </button>
              );
            };
            if (!group.menu) {
              return <div key={group.label || i} className="ws-subgroup">{group.label && <span>{group.label}</span>}{group.items.map((item) => link(item, "ws-sublink"))}</div>;
            }
            // A group of modules as one entry: the entry names the open page when it belongs to the group.
            const current = group.items.find((item) => item.id === view);
            return (
              <div key={group.label} className="ws-subgroup ws-menu">
                <button type="button" className={`ws-sublink ws-menu-button ${current ? "is-active" : ""}`} aria-haspopup="menu" aria-expanded={menu === group.label}
                  onClick={() => setMenu(menu === group.label ? null : group.label)}>
                  {group.label}{current && <em>{current.label}</em>}<ChevronDown size={13} />
                </button>
                {menu === group.label && <div className="ws-menu-list" role="menu" aria-label={group.label}>{group.items.map((item) => link(item, "ws-menu-item"))}</div>}
              </div>
            );
          })}
        </nav>

        <main className="page">
          {view === "overview" && <CostLanding job={job} go={go} invoices={invoiceSummary} />}

          {view === "mhome" && <MaintenanceLanding nav={maintenanceNav} />}

          {view === "analytics" && (
            <>
              <PageHeader view="analytics">
                <Badge tone="neutral">Trend and savings analytics upcoming</Badge>
              </PageHeader>
              {analyticsFiles.length === 0 ? (
                <section className="card">
                  <div className="empty-state">
                    <span className="empty-icon"><BarChart3 size={20} /></span>
                    <b>No data loaded yet</b>
                    <p>Cost Analytics works on the payment and network files added in Master Data. Add them there, then return here.</p>
                    <button type="button" className="button button-primary" onClick={() => go("master")}>Open Master Data <ArrowRight size={14} /></button>
                  </div>
                </section>
              ) : <AnalyticsView files={analyticsFiles} analysis={analysis} setAnalysis={setAnalysis} />}
            </>
          )}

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
              <NetworkOverview go={go} open={openInventory} onOpenSite={openInventorySite} />
            </>
          )}

          {view === "sites" && (
            <>
              <PageHeader view="sites" />
              <SiteRepository siteId={inventorySite} onSelectSite={setInventorySite} maintenance={maintenanceNav}
                preset={inventoryPreset?.page === "sites" ? inventoryPreset : null} onPresetUsed={() => setInventoryPreset(null)} />
            </>
          )}

          {view === "equipment" && (
            <>
              <PageHeader view="equipment" />
              <EquipmentRegister onOpenSite={openInventorySite} maintenance={maintenanceNav}
                preset={inventoryPreset?.page === "equipment" ? inventoryPreset : null} onPresetUsed={() => setInventoryPreset(null)} />
            </>
          )}

          {view === "quality" && (
            <>
              <PageHeader view="quality" />
              <DataQuality onOpenSite={openInventorySite} onOpenAsset={maintenanceNav.openAsset} />
            </>
          )}

          {MAINTENANCE_PAGES.includes(view) && (
            <>
              <PageHeader view={view} />
              <Maintenance view={view} state={maintenance} setState={setMaintenance} nav={maintenanceNav} />
            </>
          )}

          {/* Kept mounted (hidden) so a running batch and its results survive switching pages. */}
          {(view === "invoices" || invoicesOpened) && (
            <div className="page-stack" hidden={view !== "invoices"}>
              <PageHeader view="invoices" />
              <InvoiceView job={job} onResults={setInvoiceSummary} />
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
