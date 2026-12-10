// Site maintenance reports: choosing a site, the dialog that configures a PDF before it is generated, and the
// on-screen view of what a report holds. The PDF itself is built by the backend from the same data.
import React, { useEffect, useState } from "react";
import { Check, FileDown, History as HistoryIcon, MapPin, Search, X } from "lucide-react";
import { getSites } from "../inventory/inventoryApi.js";
import { fmt, useLoad } from "../inventory/ui.jsx";
import { downloadSiteReport, getSiteReport, getSiteReportCatalogue } from "./maintenanceApi.js";
import { ActionError, State, day, moment, useAction, useSearch } from "./mui.jsx";

const coordinates = (site) => (site.latitude === null || site.latitude === undefined ? null : `${Number(site.latitude).toFixed(5)}, ${Number(site.longitude).toFixed(5)}`);
// A site as the list endpoint or the report gives it, in the one shape used here.
export const asSite = (s) => (s ? {
  id: s.id, site_id: s.site_id, name: s.name, region: s.region, locality: s.locality || null,
  latitude: s.latitude ?? s.coordinates?.latitude ?? null, longitude: s.longitude ?? s.coordinates?.longitude ?? null
} : null);

export function SiteLine({ site }) {
  return (
    <div className="sr-site">
      <i><MapPin size={15} /></i>
      <div>
        <b>{site.name || "Unnamed site"}</b>
        <span>Site ID {site.site_id} · {site.region || "Region not recorded"}{site.locality && site.locality !== site.region ? ` · ${site.locality}` : ""}</span>
        <span>{coordinates(site) ? `Coordinates ${coordinates(site)}` : "Coordinates not recorded"}</span>
      </div>
    </div>
  );
}

// Finds a site by Site ID or name. The chosen site is shown with its region and coordinates.
export function SitePicker({ value, onChange, autoFocus }) {
  const search = useSearch();
  const { data, loading, error } = useLoad(() => (search.q ? getSites({ q: search.q, pageSize: 8 }) : Promise.resolve(null)), [search.q]);
  if (value) {
    return (
      <div className="sr-picked">
        <SiteLine site={value} />
        <button type="button" className="button button-ghost button-sm" onClick={() => onChange(null)}>Change site</button>
      </div>
    );
  }
  return (
    <div className="sr-picker">
      <div className="search-box">
        <Search size={14} />
        <input autoFocus={autoFocus} value={search.text} onChange={(e) => search.setText(e.target.value)} placeholder="Search by Site ID or site name" aria-label="Search by Site ID or site name" maxLength={120} />
        {search.text && <button type="button" onClick={() => search.setText("")} aria-label="Clear search"><X size={13} /></button>}
      </div>
      {error && <p className="ni-note">{error}</p>}
      {search.q && data && (
        data.items.length === 0 ? <p className="ni-note">No site matches “{search.q}”.</p> : (
          <ul className="sr-results">
            {data.items.map((s) => (
              <li key={s.id}>
                <button type="button" onClick={() => { onChange(asSite(s)); search.setText(""); }}>
                  <b>{s.site_id}</b><span>{s.name || "Unnamed site"}</span><small>{s.region || "Region not recorded"}</small>
                </button>
              </li>
            ))}
            {data.matching > data.items.length && <li className="sr-more">{fmt(data.matching - data.items.length)} more match; type more of the Site ID or name.</li>}
          </ul>
        )
      )}
      {!search.q && !loading && <p className="ni-note">A site is required: a site report covers exactly one site.</p>}
    </div>
  );
}

const STEPS = ["Site", "Report type", "Period", "Review"];
const today = () => new Date().toISOString().slice(0, 10);

function problem(step, { site, kind, period, dateFrom, dateTo }) {
  if (step >= 0 && !site) return "Select the site the report is for.";
  if (step >= 1 && !kind) return "Select a report type.";
  if (step >= 2 && period === "custom") {
    if (!dateFrom || !dateTo) return "Enter both dates of the custom range.";
    if (dateFrom > dateTo) return "The start date must not be after the end date.";
  }
  return null;
}

// The four steps a site PDF is configured in. Nothing is generated before the review step is confirmed.
export function SiteReportDialog({ initial = {}, onClose }) {
  const catalogue = useLoad(() => getSiteReportCatalogue(), []);
  const [site, setSite] = useState(initial.site || null);
  const [kind, setKind] = useState(initial.kind || "complete");
  const [period, setPeriod] = useState(initial.period || "all");
  const [dateFrom, setDateFrom] = useState(initial.dateFrom || "");
  const [dateTo, setDateTo] = useState(initial.dateTo || "");
  const [step, setStep] = useState(initial.site ? (initial.kind ? 3 : 1) : 0);
  const [done, setDone] = useState(null);
  const action = useAction();
  const choice = { site, kind, period, dateFrom, dateTo };
  const isLast = kind === "last";
  const preview = useLoad(() => (step === 3 && site && !problem(3, choice) ? getSiteReport(site.id, choice) : Promise.resolve(null)), [step, site?.id, kind, period, dateFrom, dateTo]);
  const kinds = catalogue.data?.kinds || [];
  const periods = catalogue.data?.periods || [];
  const chosenKind = kinds.find((k) => k.kind === kind);
  const blocked = problem(step, choice);

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const next = () => setStep((s) => (s === 1 && isLast ? 3 : s + 1));
  const back = () => setStep((s) => (s === 3 && isLast ? 1 : s - 1));
  const generate = () => action.run(async () => setDone(await downloadSiteReport(site.id, choice)));
  const report = preview.data;

  return (
    <div className="sr-backdrop" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="sr-dialog" role="dialog" aria-modal="true" aria-label="Generate a site maintenance report">
        <header>
          <div><h2>Site maintenance report</h2><p>Choose the site, the report and the period. The PDF is generated only when you confirm.</p></div>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}><X size={16} /></button>
        </header>
        <ol className="sr-steps">
          {STEPS.map((label, i) => (
            <li key={label} className={i === step ? "is-active" : i < step ? "is-done" : ""} aria-current={i === step ? "step" : undefined}>
              <i>{i < step ? <Check size={12} /> : i + 1}</i>{label}{i === 2 && isLast ? " (latest)" : ""}
            </li>
          ))}
        </ol>

        <div className="sr-body">
          {step === 0 && <><h3>Step 1 · Select the site</h3><SitePicker value={site} onChange={setSite} autoFocus /></>}

          {step === 1 && (
            <>
              <h3>Step 2 · Select the report type</h3>
              <div className="sr-kinds" role="radiogroup" aria-label="Report type">
                {kinds.filter((k) => k.kind !== "last").map((k) => (
                  <button key={k.kind} type="button" role="radio" aria-checked={kind === k.kind} className={kind === k.kind ? "is-active" : ""} onClick={() => setKind(k.kind)}>
                    <b>{k.title}</b><span>{k.description}</span>
                  </button>
                ))}
              </div>
              {kinds.filter((k) => k.kind === "last").map((k) => (
                <button key={k.kind} type="button" role="radio" aria-checked={isLast} className={`sr-last ${isLast ? "is-active" : ""}`} onClick={() => setKind(k.kind)}>
                  <HistoryIcon size={16} />
                  <span><b>{k.title}</b><span>{k.description} It is not the history of the site: it covers one activity.</span></span>
                </button>
              ))}
            </>
          )}

          {step === 2 && (
            <>
              <h3>Step 3 · Select the reporting period</h3>
              <div className="sr-periods" role="radiogroup" aria-label="Reporting period">
                {periods.map((p) => (
                  <button key={p.period} type="button" role="radio" aria-checked={period === p.period} className={period === p.period ? "is-active" : ""} onClick={() => setPeriod(p.period)}>{p.label}</button>
                ))}
              </div>
              {period === "custom" && (
                <div className="sr-dates">
                  <label>From<input type="date" value={dateFrom} max={dateTo || undefined} onChange={(e) => setDateFrom(e.target.value)} /></label>
                  <label>To<input type="date" value={dateTo} min={dateFrom || undefined} onChange={(e) => setDateTo(e.target.value)} /></label>
                </div>
              )}
              <p className="ni-note">Periods are measured back from the reference date of the application, not from the calendar date of this computer.</p>
            </>
          )}

          {step === 3 && site && (
            <>
              <h3>Step 4 · Review and generate</h3>
              <SiteLine site={site} />
              <dl className="sr-review">
                <div><dt>Report</dt><dd>{chosenKind?.title || kind}</dd></div>
                <div><dt>Reporting period</dt><dd>{report ? report.period.label : isLast ? "The latest recorded activity" : periods.find((p) => p.period === period)?.label || period}</dd></div>
                {report && <div><dt>Contents</dt><dd>{contents(report)}</dd></div>}
                {report?.latest && <div><dt>Latest activity</dt><dd>{report.latest.work_order} · {moment(report.latest.at) || "date not recorded"} · <State value={report.latest.state} /></dd></div>}
              </dl>
              {preview.loading && <p className="ni-note">Checking what is recorded for this site…</p>}
              {preview.error && <p className="sr-warning">{preview.error}</p>}
              {report && !report.has_activity && <p className="sr-warning">{report.message}</p>}
              {done && <p className="sr-done"><Check size={14} /> Generated {done.name || "the report"}{done.reference ? ` (reference ${done.reference})` : ""}. It is in your downloads.</p>}
              <ActionError error={action.error} onClose={action.clear} />
            </>
          )}
          {catalogue.error && <p className="sr-warning">{catalogue.error}</p>}
        </div>

        <footer>
          <span className="sr-hint">{blocked || (step === 3 ? "The generation is recorded in the audit history." : "")}</span>
          <button type="button" className="button button-ghost button-sm" onClick={onClose}>{done ? "Close" : "Cancel"}</button>
          {step > 0 && <button type="button" className="button button-outline button-sm" onClick={back}>Back</button>}
          {step < 3
            ? <button type="button" className="button button-primary button-sm" disabled={Boolean(blocked) || !catalogue.data} onClick={next}>Continue</button>
            : <button type="button" className="button button-primary button-sm" disabled={Boolean(blocked) || action.busy || !report || (isLast && !report.has_activity)} onClick={generate}><FileDown size={13} /> {action.busy ? "Generating…" : "Generate PDF"}</button>}
        </footer>
      </div>
    </div>
  );
}

const plural = (n, one, many = `${one}s`) => `${fmt(n)} ${n === 1 ? one : many}`;
function contents(r) {
  const s = r.summary;
  const parts = [];
  if (r.sections.includes("equipment") || r.sections.includes("equipment_maintenance")) parts.push(plural(s.equipment_records, "equipment record"));
  if (r.sections.includes("schedules")) parts.push(plural(s.schedules, "schedule"));
  if (r.sections.includes("work_orders") || r.sections.includes("last")) parts.push(plural(s.work_orders, "work order"));
  if (r.sections.includes("inspections") || r.sections.includes("last")) parts.push(plural(s.inspections, "inspection"));
  if (r.sections.includes("defects") || r.sections.includes("last")) parts.push(plural(s.defects, "defect"));
  if (r.sections.includes("approvals")) parts.push(plural(s.approvals, "approval record"));
  return parts.join(" · ") || "Site details only";
}

const SHOWN = 8;
function Table({ title, head, rows, total, empty }) {
  return (
    <div className="sr-block">
      <p className="ni-sub">{title}{total > rows.length ? ` · first ${rows.length} of ${fmt(total)}; the PDF holds all` : total ? ` · ${fmt(total)}` : ""}</p>
      {rows.length === 0 ? <p className="ni-note">{empty}</p> : (
        <div className="table-scroll">
          <table className="results-table ni-table">
            <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
            <tbody>{rows.map((cells, r) => <tr key={r}>{cells.map((c, i) => <td key={i}>{c === null || c === undefined || c === "" ? <span className="ni-missing">Not recorded</span> : c}</td>)}</tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}

const unit = (e) => (e ? `${e.type} · ${e.reference}` : "Site level");
// What the chosen report holds, on screen: the same records the PDF prints, shortened.
export function SiteReportPreview({ report: r, onOpenWorkOrder }) {
  if (!r) return null;
  const s = r.summary;
  const has = (name) => r.sections.includes(name);
  const order = (o) => (onOpenWorkOrder && o.id ? <button type="button" className="link-button" onClick={() => onOpenWorkOrder(o.id)}>{o.reference}</button> : o.reference);
  return (
    <div className="sr-preview">
      {!r.has_activity && r.message && <p className="sr-warning">{r.message}</p>}
      <div className="kpi-row">
        <Figure label="Equipment records" value={s.equipment_records} sub={`${fmt(s.equipment_verified)} verified on site`} />
        <Figure label="Schedules" value={s.schedules} sub={`${fmt(s.schedules_completed)} completed`} />
        <Figure label="Overdue" value={s.schedules_overdue} sub={`against ${r.reference_date}`} tone={s.schedules_overdue ? "bad" : undefined} />
        <Figure label="Work orders" value={s.work_orders} sub={`${fmt(s.work_orders_open)} open`} />
        <Figure label="Checks" value={s.checks_passed + s.checks_failed + s.checks_not_applicable} sub={`${fmt(s.checks_passed)} passed · ${fmt(s.checks_failed)} failed`} />
        <Figure label="Open defects" value={s.defects_open} sub={`${fmt(s.defects_critical_open)} critical`} tone={s.defects_critical_open ? "bad" : s.defects_open ? "warn" : undefined} />
        <Figure label="Pending approvals" value={s.approvals_pending} sub={`of ${fmt(s.approvals)} submissions`} tone={s.approvals_pending ? "warn" : undefined} />
      </div>
      {has("last") && r.latest && (
        <p className="ni-note">Latest recorded activity: {r.latest.work_order} on {moment(r.latest.at) || "a date not recorded"}, {unit(r.latest.equipment)}, {r.latest.technician || "no technician recorded"}. Status: <State value={r.latest.state} /></p>
      )}
      {(has("equipment") || has("equipment_maintenance")) && (
        <Table title="Equipment" total={r.equipment.length} empty="No equipment record is held for this site."
          head={["Equipment ID", "Type", "Manufacturer", "Model", "Serial number", "Schedules", "Work orders", "Open defects"]}
          rows={r.equipment.slice(0, SHOWN).map((e) => [e.reference, e.type, e.manufacturer, e.model, e.serial_number, fmt(e.maintenance.schedules), fmt(e.maintenance.work_orders), fmt(e.maintenance.open_defects)])} />
      )}
      {has("schedules") && (
        <Table title="Preventive maintenance schedule" total={r.schedules.length} empty="No schedule of this site falls in the period."
          head={["Schedule", "Equipment", "Frequency", "Due", "Status"]}
          rows={r.schedules.slice(0, SHOWN).map((x) => [x.reference, unit(x.equipment), x.frequency, x.due_date, <State value={x.timing === "overdue" ? "overdue" : x.state} />])} />
      )}
      {(has("work_orders") || has("last")) && (
        <Table title="Work orders" total={r.work_orders.length} empty="No work order of this site falls in the period."
          head={["Work order", "Equipment", "Planned", "Technician", "Carried out", "Status"]}
          rows={r.work_orders.slice(0, SHOWN).map((o) => [order(o), unit(o.equipment), o.planned_date, o.technician, moment(o.completed_at || o.started_at), <State value={o.state} />])} />
      )}
      {(has("inspections") || has("last")) && (
        <Table title="Inspections and checklist results" total={r.inspections.length} empty="No inspection of this site falls in the period."
          head={["Inspection", "Equipment", "Checklist", "Inspected", "Passed", "Failed", "Not recorded"]}
          rows={r.inspections.slice(0, SHOWN).map((i) => [i.reference, unit(i.equipment), i.checklist, day(i.completed_at || i.started_at), fmt(i.passed), fmt(i.failed), fmt(i.not_recorded.length)])} />
      )}
      {(has("defects") || has("last")) && (
        <Table title="Defects and corrective actions" total={r.defects.length} empty="No defect of this site falls in the period."
          head={["Defect", "Equipment", "Description", "Severity", "Identified", "Status", "Corrective action"]}
          rows={r.defects.slice(0, SHOWN).map((d) => [d.reference, unit(d.equipment), d.description, d.severity, d.identified_on, <State value={d.state} />,
            d.actions.length ? d.actions.map((a) => `${a.reference} (${a.overdue ? "overdue" : a.state})`).join(", ") : "None raised"])} />
      )}
      {has("approvals") && (
        <Table title="Approvals" total={r.approvals.length} empty="No submission of this site falls in the period."
          head={["Work order", "Submitted by", "Submitted", "Manager", "Decision", "Decided"]}
          rows={r.approvals.slice(0, SHOWN).map((a) => [a.work_order, a.submitted_by, moment(a.submitted_at), a.manager, <State value={a.decision} />, moment(a.decided_at)])} />
      )}
      {has("evidence") && (
        <p className="ni-note">Evidence: {plural(s.evidence_files, "uploaded file")}.{s.evidence_placeholders ? ` ${plural(s.evidence_placeholders, "placeholder")} without a file ${s.evidence_placeholders === 1 ? "is" : "are"} not counted as evidence.` : ""}</p>
      )}
      <p className="mm-disclosure">{r.source_note}</p>
    </div>
  );
}

function Figure({ label, value, sub, tone }) {
  return <div className={`kpi ${tone ? `is-${tone}` : ""}`}><span>{label}</span><strong>{fmt(value)}</strong>{sub && <small>{sub}</small>}</div>;
}
