// Maintenance Reports: the report-generation centre. A site report is configured, previewed on screen and
// generated as a PDF document by the backend; the network-wide reports are previewed and downloaded as Excel.
import React, { useEffect, useState } from "react";
import { Download, FileDown, FileSpreadsheet, FileText, History as HistoryIcon, Radar } from "lucide-react";
import { downloadReport, getOptions, getReport, getReports, getSiteReport, getSiteReportCatalogue } from "./maintenanceApi.js";
import { getSite } from "../inventory/inventoryApi.js";
import { LoadState, Select, fmt, useLoad } from "../inventory/ui.jsx";
import { ActionError, Disclosure, Tabs, compositionText, useAction } from "./mui.jsx";
import { SitePicker, SiteReportDialog, SiteReportPreview, asSite } from "./SiteReports.jsx";

// `preset`: { siteId, _action } handed over by Site Details or Site Maintenance 360 (`action` is "pdf" or "last").
export default function Reports({ nav, preset, action: opening, onPresetUsed }) {
  const [tab, setTab] = useState("site");
  const [site, setSite] = useState(null);
  const [kind, setKind] = useState("complete");
  const [period, setPeriod] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [dialog, setDialog] = useState(null);
  const catalogue = useLoad(() => getSiteReportCatalogue(), []);

  useEffect(() => {
    if (!preset?.siteId) return undefined;
    getSite(preset.siteId).then((s) => {
      const chosen = asSite({ ...s, latitude: s.coordinates.latitude, longitude: s.coordinates.longitude });
      setTab("site");
      setSite(chosen);
      if (opening === "last") setKind("last");
      if (opening) setDialog({ site: chosen, kind: opening === "last" ? "last" : "complete", period: "all" });
    }).catch(() => {});
    if (onPresetUsed) onPresetUsed();
    return undefined;
  }, [preset?.siteId]);

  const isLast = kind === "last";
  const custom = period === "custom" && !isLast;
  const ready = site && (!custom || (dateFrom && dateTo && dateFrom <= dateTo));
  const choice = { kind, period: isLast ? "all" : period, dateFrom, dateTo };
  const report = useLoad(() => (ready ? getSiteReport(site.id, choice) : Promise.resolve(null)), [site?.id, kind, choice.period, custom ? dateFrom : "", custom ? dateTo : "", ready]);
  const kinds = catalogue.data?.kinds || [];
  const periods = catalogue.data?.periods || [];

  return (
    <div className="mm-stack">
      <Tabs label="Reports" value={tab} onChange={setTab} tabs={[["site", "Site report (PDF)"], ["network", "Network reports (Excel)"]]} />

      {tab === "site" && (
        <>
          <section className="card">
            <div className="card-head">
              <div><h2><FileText size={15} /> Site maintenance report</h2><p>A PDF document for one site: its equipment, schedule, work orders, checklist results, defects, evidence and approvals.</p></div>
            </div>
            <LoadState error={catalogue.error} loading={catalogue.loading}>
              <div className="sr-config">
                <div className="sr-field"><span>1 · Site</span><SitePicker value={site} onChange={setSite} /></div>
                <div className="sr-field">
                  <span>2 · Report type</span>
                  <Select value={kind} onChange={setKind} label="Report type">
                    {kinds.map((k) => <option key={k.kind} value={k.kind}>{k.title}</option>)}
                  </Select>
                  <p className="ni-note">{kinds.find((k) => k.kind === kind)?.description}</p>
                </div>
                <div className="sr-field">
                  <span>3 · Reporting period</span>
                  {isLast ? <p className="ni-note">The latest recorded maintenance activity of the site is found automatically.</p> : (
                    <>
                      <Select value={period} onChange={setPeriod} label="Reporting period">
                        {periods.map((p) => <option key={p.period} value={p.period}>{p.label}</option>)}
                      </Select>
                      {custom && (
                        <div className="sr-dates">
                          <label>From<input type="date" value={dateFrom} max={dateTo || undefined} onChange={(e) => setDateFrom(e.target.value)} /></label>
                          <label>To<input type="date" value={dateTo} min={dateFrom || undefined} onChange={(e) => setDateTo(e.target.value)} /></label>
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
              <div className="mm-actions">
                <button type="button" className="button button-primary button-sm" onClick={() => setDialog(site ? { site, kind, period: choice.period, dateFrom, dateTo } : {})}><FileDown size={13} /> Generate PDF</button>
                <button type="button" className="button button-outline button-sm" onClick={() => setDialog(site ? { site, kind: "last" } : { kind: "last" })}><HistoryIcon size={13} /> Last Maintenance Report</button>
                {site && nav && <button type="button" className="button button-outline button-sm" onClick={() => nav.go("m360", { siteId: String(site.id) })}><Radar size={13} /> Site Maintenance 360</button>}
                <span className="ni-note">{site ? "Generate PDF opens the configuration for review before anything is produced." : "Select a site to preview its report. A site is required for every site report."}</span>
              </div>
            </LoadState>
          </section>

          {site && (
            <section className="card">
              <div className="card-head">
                <div>
                  <h2><FileText size={15} /> Preview · {report.data?.title || "Site report"}</h2>
                  <p>{site.name || "Unnamed site"} · Site ID {site.site_id}{report.data ? ` · ${report.data.period.label}` : ""}</p>
                </div>
              </div>
              {!ready && <p className="ni-note">Enter both dates of the custom range, the start date first.</p>}
              <LoadState error={report.error} loading={ready && report.loading}>
                <SiteReportPreview report={report.data} onOpenWorkOrder={nav?.openWorkOrder} />
              </LoadState>
            </section>
          )}
        </>
      )}

      {tab === "network" && <NetworkReports />}
      {dialog && <SiteReportDialog initial={dialog} onClose={() => setDialog(null)} />}
    </div>
  );
}

// The network-wide reports: one row per site, equipment record, region, work order, defect and so on.
function NetworkReports() {
  const [kind, setKind] = useState("");
  const [region, setRegion] = useState("");
  const list = useLoad(() => getReports(), []);
  const options = useLoad(() => getOptions(), []).data;
  const chosen = kind || list.data?.items[0]?.kind || "";
  const { data: report, error, loading } = useLoad(() => (chosen ? getReport(chosen, region) : Promise.resolve(null)), [chosen, region]);
  const action = useAction();
  return (
    <>
      <LoadState error={list.error} loading={list.loading}>
        {list.data && (
          <section className="card">
            <div className="card-head"><div><h2><FileSpreadsheet size={15} /> Network reports</h2><p>Across all sites or one region, previewed below and downloaded as an Excel workbook.</p></div></div>
            <div className="ni-toolbar">
              <Select value={chosen} onChange={setKind} label="Report">
                {list.data.items.map((r) => <option key={r.kind} value={r.kind}>{r.title}</option>)}
              </Select>
              <Select value={region} onChange={setRegion} label="Region">
                <option value="">All regions</option>
                {(options?.regions || []).map((r) => <option key={r} value={r}>{r}</option>)}
              </Select>
              <button type="button" className="button button-primary button-sm" disabled={!chosen || action.busy} onClick={() => action.run(() => downloadReport(chosen, region))}><Download size={13} /> Download Excel</button>
            </div>
            <p className="ni-note">{list.data.note}</p>
            <ActionError error={action.error} onClose={action.clear} />
          </section>
        )}
      </LoadState>
      <LoadState error={error} loading={loading}>
        {report && (
          <section className="card">
            <div className="card-head"><div><h2><FileSpreadsheet size={15} /> {report.title}{report.region ? ` · ${report.region}` : ""}</h2><p>{report.description}</p></div></div>
            <p className="ni-note">
              {fmt(report.row_count)} rows{report.row_count > report.rows.length ? `; the first ${fmt(report.rows.length)} are shown and the Excel download holds all of them` : ""} · reference date {report.reference_date} · records behind the report: {compositionText(report.composition)}.
            </p>
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead><tr>{report.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                <tbody>
                  {report.rows.map((row, r) => <tr key={r}>{row.map((cell, c) => <td key={c} className={typeof cell === "number" ? "num" : ""}>{cell === null || cell === "" ? "—" : typeof cell === "number" ? cell.toLocaleString() : String(cell)}</td>)}</tr>)}
                  {report.rows.length === 0 && <tr><td colSpan={report.columns.length} className="empty-row">No record falls in this report for the chosen region.</td></tr>}
                </tbody>
              </table>
            </div>
            <Disclosure text={report.disclosure} />
          </section>
        )}
      </LoadState>
    </>
  );
}
