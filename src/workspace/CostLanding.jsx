// Telecom Cost Optimization: the landing page of the cost workspace.
// Cost figures exist once master data has been built in this session; they come from that run, from the site
// benchmark built on it and from the latest invoice validation. A figure that has no source yet says so.
import React, { useEffect, useState } from "react";
import { AlertTriangle, BarChart3, Banknote, Database, FileCheck2, FileWarning, MapPin, Play, Receipt, RadioTower, Scale, ShieldCheck } from "lucide-react";
import { getGis } from "../api.js";
import { Columns, Distribution, Intelligence, ModuleCard, Ranked, Section, Stat, compact, num } from "./parts.jsx";

const HIGH_COST_FACTOR = 3; // a site is listed as high-cost when its total exceeds this many times the median site
const INVOICE_STATUS = [["matched", "Matched", "#0e9384"], ["exceptions", "Exceptions", "#b42318"], ["review", "Needs review", "#f79009"], ["not_found", "Not in payment data", "#5925dc"], ["unreadable", "Unreadable", "#98a2b3"]];
const CHECKS = { vendor_name: "Vendor name", amount: "Amount", bank: "Bank details" };

export default function CostLanding({ job, go, invoices }) {
  const completed = job?.status === "completed";
  const running = job && (job.status === "queued" || job.status === "running");
  const metrics = completed ? job.metrics : null;
  const [gis, setGis] = useState(null);
  const [gisError, setGisError] = useState("");
  useEffect(() => {
    setGis(null);
    setGisError("");
    if (!completed) return undefined;
    let live = true;
    getGis(job.job_id).then((data) => live && setGis(data)).catch((err) => live && setGisError(err.message || "The benchmark could not be loaded."));
    return () => { live = false; };
  }, [completed, job?.job_id]);

  const paid = (gis?.sites || []).filter((s) => typeof s.payment_total === "number" && s.payment_total > 0);
  const total = paid.reduce((sum, s) => sum + s.payment_total, 0);
  const rental = paid.reduce((sum, s) => sum + (s.rental_total || 0), 0);
  const electricity = paid.reduce((sum, s) => sum + (s.electricity_total || 0), 0);
  const sorted = paid.slice().sort((a, b) => b.payment_total - a.payment_total);
  const median = sorted.length ? sorted[Math.floor(sorted.length / 2)].payment_total : 0;
  const high = median > 0 ? sorted.filter((s) => s.payment_total > HIGH_COST_FACTOR * median) : [];
  const regions = Object.entries(paid.reduce((acc, s) => { if (s.region) acc[s.region] = (acc[s.region] || 0) + s.payment_total; return acc; }, {}))
    .map(([label, value]) => ({ label, value })).sort((a, b) => b.value - a.value);
  const quarters = gis?.chart?.has_dates ? gis.chart.quarters.map((q) => ({ label: q.quarter, rental: q.rental, electricity: q.electricity })) : [];
  const dated = quarters.some((q) => q.rental || q.electricity);
  const unmapped = metrics && typeof metrics.input_rows === "number" && typeof metrics.site_id_derived === "number" ? metrics.input_rows - metrics.site_id_derived : null;
  const waitRun = "Build the master database first";
  const waitGis = !completed ? waitRun : gisError ? "The benchmark could not be loaded" : !gis ? "Loading…" : paid.length === 0 ? "No payment is linked to a site" : null;
  const waitInvoices = invoices ? null : "No invoices validated in this session";
  const pending = invoices ? invoices.exceptions + invoices.review + invoices.not_found : null;

  return (
    <>
      <div className="ws-hero">
        <div>
          <span className="ws-hero-eyebrow">Telecom Cost Optimization workspace</span>
          <h1>Telecom Cost Optimization</h1>
          <p>Gain visibility into telecom expenditure, identify cost inefficiencies and strengthen financial control across network operations.</p>
        </div>
        <div className="ws-hero-actions">
          <button type="button" className="button is-solid" onClick={() => go("master")}><Play size={14} /> {completed ? "New master data run" : "Build master database"}</button>
          <button type="button" className="button" onClick={() => go("invoices")}><FileCheck2 size={14} /> Validate invoices</button>
          <button type="button" className="button" onClick={() => go("gis")}><MapPin size={14} /> Benchmark sites</button>
        </div>
      </div>

      {!completed && (
        <div className="empty-state">
          <span className="empty-icon"><Database size={20} /></span>
          <b>{running ? `Master data run in progress · ${job.progress}%` : job?.status === "failed" ? "The last master data run failed" : "No cost data is loaded yet"}</b>
          <p>Cost figures are computed from the payment and network data of a master data run. Runs are held for the current session only, so the figures below fill in once a run completes.</p>
          <button type="button" className="button button-primary" onClick={() => go("master")}>Open Master Data</button>
        </div>
      )}

      <Section title="Overview" sub={completed ? `From the master data run finished ${job.finished_at?.replace("T", " ") || ""}${gis?.payment_file ? ` · payment data: ${gis.payment_file}` : ""}. Amounts are in the currency of the payment data.` : "Figures appear as each source becomes available."}>
        <div className="ws-stats">
          <Stat icon={Banknote} label="Network expenditure linked to sites" value={compact(total)} title={num(total, 2)} sub={`${num(paid.reduce((sum, s) => sum + s.payment_count, 0))} payments at ${num(paid.length)} sites`} unavailable={waitGis} onClick={waitGis ? undefined : () => go("gis")} />
          <Stat icon={Receipt} label="Payment records" value={num(metrics?.input_rows)} sub={metrics ? `${num(metrics.output_rows)} in the master output` : ""} unavailable={completed ? null : waitRun} onClick={completed ? () => go("master") : undefined} />
          <Stat icon={RadioTower} label="Sites analysed" value={num(paid.length)} sub={gis ? `of ${num(gis.sites.length)} sites in the site list` : ""} unavailable={waitGis} onClick={waitGis ? undefined : () => go("gis")} />
          <Stat icon={Scale} label="High-cost sites" value={num(high.length)} sub={`above ${HIGH_COST_FACTOR}× the median site total`} tone={high.length ? "warn" : undefined} unavailable={waitGis} onClick={waitGis ? undefined : () => go("gis")} />
          <Stat icon={ShieldCheck} label="Invoices validated" value={num(invoices?.invoices)} sub={invoices ? `${num(invoices.matched)} matched` : ""} unavailable={waitInvoices} onClick={() => go("invoices")} />
          <Stat icon={FileWarning} label="Pending validation exceptions" value={num(pending)} sub="exceptions, to review, or not found" tone={pending ? "bad" : undefined} unavailable={waitInvoices} onClick={() => go("invoices")} />
          <Stat icon={AlertTriangle} label="Invoice value at risk" value={compact(invoices?.value_at_risk)} title={num(invoices?.value_at_risk, 2)} sub="as calculated by Invoice Validation" tone={invoices?.value_at_risk ? "bad" : undefined} unavailable={waitInvoices} onClick={() => go("invoices")} />
        </div>
      </Section>

      <Intelligence
        method={`Findings from fixed rules applied to the latest run: site totals compared with the median site, mapping results and invoice checks. They point to where to look; they are not measured savings.`}
        empty={completed ? "No rule is triggered by the current run." : "Findings appear once a master data run has completed. Nothing is estimated in the meantime."}
        insights={insights({ metrics, unmapped, high, median, paid, invoices, go })} />

      {completed && !waitGis && (
        <Section title="Expenditure" sub="Payments linked to network sites in the latest run. Select a bar to open the Site Benchmark.">
          <div className="ws-grid">
            <article className="ws-chart"><h3>Rental versus electricity</h3>
              <Distribution unit="expenditure" rows={[{ label: "Rental", value: rental, color: "#00338d" }, { label: "Electricity", value: electricity, color: "#7fa6ff" }]} /></article>
            {dated && (
              <article className="ws-chart"><h3>Quarterly expenditure, {gis.chart.year}</h3><p>All payment rows dated in {gis.chart.year}, linked to a site or not.</p>
                <Columns periods={quarters} series={[{ key: "rental", label: "Rental", color: "#00338d" }, { key: "electricity", label: "Electricity", color: "#7fa6ff" }]} /></article>
            )}
            <article className="ws-chart"><h3>Highest-cost sites</h3><p>Ten largest site totals; median site {compact(median)}.</p>
              <Ranked format={compact} rows={sorted.slice(0, 10).map((s) => ({ label: `${s.site_id}${s.site_name ? ` · ${s.site_name}` : ""}`, value: s.payment_total, note: s.region || "" }))} onSelect={() => go("gis")} /></article>
            {regions.length > 1 && (
              <article className="ws-chart"><h3>Expenditure by region</h3><p>Regions as stated in the site list.</p>
                <Ranked format={compact} color="#1e49e2" rows={regions.slice(0, 10)} onSelect={() => go("gis")} /></article>
            )}
          </div>
        </Section>
      )}

      {invoices && (
        <Section title="Invoice validation" sub={`Latest validation in this session, checked against ${invoices.data_source}.`}>
          <div className="ws-grid">
            <article className="ws-chart"><h3>Validation status</h3>
              <Distribution unit="invoices" rows={INVOICE_STATUS.map(([key, label, color]) => ({ label, value: invoices[key] || 0, color }))} onSelect={() => go("invoices")} /></article>
            <article className="ws-chart"><h3>Mismatches by check</h3><p>What did not agree with the payment data.</p>
              <Ranked color="#b42318" empty="No vendor, amount or bank mismatch was found." rows={Object.entries(invoices.mismatches_by_check || {}).map(([key, value]) => ({ label: CHECKS[key] || key, value }))} onSelect={() => go("invoices")} /></article>
          </div>
        </Section>
      )}

      <Section title="Modules" sub="Everything in this workspace.">
        <div className="ws-modules">
          <ModuleCard icon={MapPin} title="Site Benchmark" desc="Compare each site's cost with the sites around it." cta="Open Site Benchmark" onOpen={() => go("gis")}
            points={["Compare site rental and electricity costs", "Identify high-cost sites", "Review nearby-site benchmarks", "Explore geographic cost distribution"]} />
          <ModuleCard icon={FileCheck2} title="Invoice Validation" desc="Check invoices against the payment data." cta="Validate Invoices" onOpen={() => go("invoices")}
            points={["Upload invoices", "Validate invoice information", "Review mismatches", "Investigate exceptions"]} />
          <ModuleCard icon={Database} title="Master Data" desc="The consolidated network and payment records." cta="Open Master Data" onOpen={() => go("master")}
            points={["Explore consolidated network and payment records", "Search site and vendor information", "Review mappings", "Investigate exceptions"]} />
          <ModuleCard icon={BarChart3} title="Cost Analytics" desc="Breakdowns and red flags over the loaded data." cta="Explore Analytics" onOpen={() => go("analytics")} accent="upcoming"
            badge={<span className="ws-tag">More coming</span>}
            points={["Available now: data analytics over the files loaded in Master Data", "Upcoming: saved cost dashboards and trend analysis across runs"]} />
        </div>
      </Section>
    </>
  );
}

function insights({ metrics, unmapped, high, median, paid, invoices, go }) {
  const out = [];
  if (high.length > 0) {
    const top = high[0];
    out.push({
      priority: high.length >= 0.05 * paid.length ? "high" : "medium", title: "Sites with unusually high cost",
      observed: `${num(high.length)} of ${num(paid.length)} paid sites have a total above ${HIGH_COST_FACTOR}× the median site (${compact(median)}). The largest is site ${top.site_id}${top.site_name ? ` (${top.site_name})` : ""} at ${compact(top.payment_total)}.`,
      source: "Payments linked to sites in the latest master data run",
      action: "Compare each of these sites with its neighbours in Site Benchmark before drawing a conclusion; a high total can be justified by the site.",
      cta: "Open Site Benchmark", onOpen: () => go("gis")
    });
  }
  if (unmapped !== null && unmapped > 0) {
    out.push({
      priority: unmapped / metrics.input_rows >= 0.1 ? "high" : "medium", title: "Payments that could not be mapped to a site",
      observed: `${num(unmapped)} of ${num(metrics.input_rows)} payment records (${((unmapped / metrics.input_rows) * 100).toFixed(1)}%) have no Site ID after the mapping rules were applied.`,
      source: "Master data run metrics",
      action: "Review the unmapped records and the exceptions report; expenditure that is not tied to a site cannot be benchmarked.",
      cta: "Open Master Data", onOpen: () => go("master")
    });
  }
  if (metrics?.conflicting_records > 0) {
    out.push({
      priority: "medium", title: "Conflicting site mappings need a decision",
      observed: `${num(metrics.conflicting_records)} records were mapped by more than one rule to different sites and are flagged for review.`,
      source: "Master data run metrics",
      action: "Resolve the conflicts in Master Data so each payment counts against one site.",
      cta: "Review flagged records", onOpen: () => go("master")
    });
  }
  if (invoices && invoices.exceptions > 0) {
    const [check, count] = Object.entries(invoices.mismatches_by_check || {}).sort((a, b) => b[1] - a[1])[0] || [];
    out.push({
      priority: "high", title: "Invoice exceptions to investigate",
      observed: `${num(invoices.exceptions)} of ${num(invoices.invoices)} invoices do not agree with the payment data${count ? `; the most frequent mismatch is ${String(CHECKS[check] || check).toLowerCase()} (${num(count)})` : ""}. Value at risk as calculated by Invoice Validation: ${num(invoices.value_at_risk, 2)}.`,
      source: "Latest invoice validation in this session",
      action: "Open each exception beside its invoice and confirm the vendor, amount and bank details with the source documents.",
      cta: "Open Invoice Validation", onOpen: () => go("invoices")
    });
  }
  if (invoices && invoices.not_found > 0) {
    out.push({
      priority: "medium", title: "Invoices with no matching payment",
      observed: `${num(invoices.not_found)} invoices were not found in the payment data.`,
      source: "Latest invoice validation in this session",
      action: "Check whether these invoices are unpaid, paid under another reference, or belong to a different period.",
      cta: "Open Invoice Validation", onOpen: () => go("invoices")
    });
  }
  return out;
}
