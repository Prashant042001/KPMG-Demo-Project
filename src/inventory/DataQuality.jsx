// Data Quality: open import issues (decisions kept apart from notices), unverified records, corrected coordinates,
// missing equipment information and the limits of the source data.
import React, { useEffect, useRef, useState } from "react";
import { BarChart3, ClipboardList, Info, Search, ShieldAlert, X } from "lucide-react";
import { getDataQuality, getIssues } from "./inventoryApi.js";
import { DuplicateReview, IssueResolve } from "../maintenance/Governance.jsx";
import { Bars, Kpi, LoadState, Missing, Pager, Select, SourceRef, fmt, useLoad, words } from "./ui.jsx";

const KINDS = [
  ["review", "Needs a decision", "A source row was held, or a value left out, until someone decides."],
  ["notice", "Notices", "A documented rule was applied. Recorded for the audit trail; no decision is pending."]
];

function Issues({ onOpenSite, view, setView, regions }) {
  const { severity, code, region } = view;
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(text.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [text]);

  useEffect(() => setPage(1), [severity, code, region]);

  const { data, error, loading } = useLoad(() => getIssues({ severity, code, region, q, page, pageSize }), [severity, code, region, q, page, pageSize, version]);
  const rows = data?.items || [];
  const kind = KINDS.find(([key]) => key === severity);
  const choose = (key) => setView({ ...view, severity: key, code: "" });

  return (
    <section className="card">
      <div className="card-head">
        <div><h2><ClipboardList size={15} /> Unresolved import issues</h2><p>{kind[2]}{region ? ` Showing issues linked to sites in ${region}.` : ""}</p></div>
      </div>
      <div className="ni-toolbar">
        <div className="seg" role="tablist" aria-label="Kind of issue">
          {KINDS.map(([key, label]) => (
            <button type="button" key={key} role="tab" aria-selected={severity === key} className={severity === key ? "is-active" : ""} onClick={() => choose(key)}>
              {label} · {fmt(data?.counts?.[key])}
            </button>
          ))}
        </div>
        <Select value={code} onChange={(v) => setView({ ...view, code: v })} label="Issue">
          <option value="">All issues of this kind</option>
          {(data?.codes || []).map((c) => <option key={c.code} value={c.code}>{words(c.code)} ({fmt(c.count)})</option>)}
        </Select>
        <Select value={region} onChange={(v) => setView({ ...view, region: v })} label="Region">
          <option value="">All regions</option>
          {regions.map((r) => <option key={r} value={r}>{r}</option>)}
        </Select>
        {(code || region) && <button type="button" className="link-button" onClick={() => setView({ ...view, code: "", region: "" })}>Clear filters</button>}
        <div className="search-box">
          <Search size={14} />
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search by site name" aria-label="Search issues" maxLength={120} />
          {text && <button type="button" onClick={() => setText("")} aria-label="Clear search"><X size={13} /></button>}
        </div>
      </div>

      <LoadState error={error} loading={loading}>
        {data && (
          <>
            <div className="table-scroll">
              <table className="results-table ni-table">
                <thead><tr><th>Issue</th><th>Area</th><th>Site name in source</th><th>Linked site</th><th>Source</th><th>Explanation</th><th>Decision</th></tr></thead>
                <tbody>
                  {rows.map((i) => (
                    <tr key={i.id}>
                      <td className="strong">{words(i.code)}</td>
                      <td>{words(i.category)}</td>
                      <td>{i.subject || <Missing text="Not stated" />}</td>
                      <td>{i.site
                        ? <button type="button" className="link-button" onClick={() => onOpenSite(i.site.id)}>{i.site.site_id}</button>
                        : <Missing text="Not linked to a site" />}</td>
                      <td><SourceRef source={i.source} /></td>
                      <td className="wrap">{i.message}</td>
                      <td className="wrap">{i.severity === "review" ? <IssueResolve issue={i} onResolved={() => setVersion((v) => v + 1)} /> : null}</td>
                    </tr>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={7} className="empty-row">No open issues of this kind match.</td></tr>}
                </tbody>
              </table>
            </div>
            <Pager data={data} noun="issues" setPage={setPage} pageSize={pageSize} setPageSize={(n) => { setPageSize(n); setPage(1); }} />
          </>
        )}
      </LoadState>
    </section>
  );
}

const AREAS = { gps: "Coordinates", data_quality: "Equipment values", equipment_reconciliation: "Equipment matched to sites", site_reconciliation: "Site list" };

export default function DataQuality({ onOpenSite, onOpenAsset }) {
  const { data, error, loading } = useLoad(() => getDataQuality(), []);
  const [view, setView] = useState({ severity: "review", code: "", region: "" });
  const list = useRef(null);
  if (!data) return <LoadState loading={loading} error={error} />;

  // A bar of a chart shows its issues in the list below.
  const show = (next) => {
    setView({ ...view, ...next });
    list.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const spread = data.distribution;
  const byCode = (severity) => spread.codes.filter((c) => c.severity === severity)
    .map((c) => ({ label: words(c.code), value: c.issues, code: c.code }));
  const linked = spread.regions.filter((r) => r.region !== null);
  const unlinked = spread.regions.find((r) => r.region === null);

  const { issues, unverified, coordinates, limitations } = data;
  const recorded = data.equipment.filter((e) => e.assets > 0);
  const limits = [
    limitations.equipment_types_without_records.length > 0 && `No records exist for these equipment types, because no source describes them: ${limitations.equipment_types_without_records.join(", ")}.`,
    limitations.sites_without_equipment > 0 && `${fmt(limitations.sites_without_equipment)} sites have no equipment records. This means no source row was linked to them, not that they have no equipment.`,
    limitations.site_rows_held > 0 && `${fmt(limitations.site_rows_held)} site rows from the source are held and not loaded, until their Site ID is confirmed.`,
    limitations.equipment_rows_held > 0 && `${fmt(limitations.equipment_rows_held)} equipment findings are held, mostly rows whose site name does not match exactly one site.`,
    limitations.sites_without_usable_coordinates > 0 && `${fmt(limitations.sites_without_usable_coordinates)} sites have no usable coordinates and are not placed on a map.`,
    limitations.sites_with_unknown_status > 0 && `${fmt(limitations.sites_with_unknown_status)} sites have no operational status: the source does not state one.`,
    unverified.assets > 0 && "Serial numbers, condition and most technical specifications are not in the source and are left empty."
  ].filter(Boolean);

  return (
    <>
      <div className="kpi-row is-card">
        <Kpi label="Issues needing a decision" value={fmt(issues.review)} tone={issues.review ? "warn" : "ok"} />
        <Kpi label="Notices" value={fmt(issues.notice)} sub="rules applied, for the record" />
        <Kpi label="Unverified sites" value={fmt(unverified.sites)} sub={`of ${fmt(unverified.sites_total)}`} />
        <Kpi label="Unverified assets" value={fmt(unverified.assets)} sub={`of ${fmt(unverified.assets_total)}`} />
        <Kpi label="Corrected GPS coordinates" value={fmt(coordinates.corrected)} sub={`${fmt(coordinates.original)} used as supplied`} />
        <Kpi label="Coordinates to confirm" value={fmt(coordinates.needs_confirmation + coordinates.none)} tone={coordinates.needs_confirmation ? "bad" : undefined} sub="not used on maps" />
      </div>

      <section className="card">
        <div className="card-head">
          <div><h2><BarChart3 size={15} /> Where the open issues are</h2><p>Select a bar to list its issues below. Decisions and notices are counted apart.</p></div>
        </div>
        <div className="ni-grid">
          <div>
            <p className="ni-sub">Needing a decision, by issue</p>
            <Bars rows={byCode("review")} unit="issues" limit={8} onSelect={(r) => show({ severity: "review", code: r.code, region: "" })} />
          </div>
          <div>
            <p className="ni-sub">Notices, by rule applied</p>
            <Bars rows={byCode("notice")} unit="notices" limit={8} onSelect={(r) => show({ severity: "notice", code: r.code, region: "" })} />
            <p className="ni-sub" style={{ marginTop: 12 }}>By area: decisions / notices</p>
            <ul className="ni-list">
              {spread.categories.map((c) => <li key={c.category}>{AREAS[c.category] || words(c.category)}: <b>{fmt(c.review)}</b> / {fmt(c.notice)}</li>)}
            </ul>
          </div>
          <div>
            <p className="ni-sub">Needing a decision, by region of the site</p>
            <Bars rows={linked.filter((r) => r.review > 0).sort((a, b) => b.review - a.review).map((r) => ({ label: r.region, value: r.review }))}
              unit="regions" limit={8} onSelect={(r) => show({ severity: "review", code: "", region: r.label })} />
            {unlinked && unlinked.review > 0 && (
              <p className="ni-note">{fmt(unlinked.review)} more are not linked to a site, mostly source rows whose site could not be matched.</p>
            )}
          </div>
        </div>
      </section>

      <div ref={list}>
        <Issues onOpenSite={onOpenSite} view={view} setView={setView} regions={linked.map((r) => r.region).sort()} />
      </div>

      <DuplicateReview onOpenSite={onOpenSite} onOpenAsset={onOpenAsset} />

      <section className="card">
        <div className="card-head">
          <div><h2><ShieldAlert size={15} /> Missing equipment information</h2><p>Assets of each type that lack a value, and how many carry each technical specification. Empty means the source does not state it.</p></div>
        </div>
        <div className="table-scroll">
          <table className="results-table ni-table">
            <thead>
              <tr>
                <th>Equipment type</th><th>Category</th><th className="num">Assets</th><th className="num">No manufacturer</th><th className="num">No model</th>
                <th className="num">No serial number</th><th className="num">No installation date</th><th className="num">No status</th><th className="num">No condition</th>
                <th>Specifications recorded</th>
              </tr>
            </thead>
            <tbody>
              {recorded.map((e) => (
                <tr key={e.code}>
                  <td className="strong">{e.name}</td>
                  <td>{e.category}</td>
                  <td className="num">{fmt(e.assets)}</td>
                  <td className="num">{fmt(e.missing.manufacturer)}</td>
                  <td className="num">{fmt(e.missing.model)}</td>
                  <td className="num">{fmt(e.missing.serial_number)}</td>
                  <td className="num">{fmt(e.missing.installed_on)}</td>
                  <td className="num">{fmt(e.missing.status)}</td>
                  <td className="num">{fmt(e.missing.condition)}</td>
                  <td><span className="ni-coverage">{e.specifications.map((s) => <span key={s.key}>{s.label} <b>{fmt(s.recorded)}</b></span>)}</span></td>
                </tr>
              ))}
              {recorded.length === 0 && <tr><td colSpan={10} className="empty-row">No equipment is recorded.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-head"><div><h2><Info size={15} /> Source-data limitations</h2><p>What the stored inventory cannot tell you, given the sources it was built from.</p></div></div>
        {limits.length ? <ul className="ni-list">{limits.map((l) => <li key={l}>{l}</li>)}</ul> : <p className="ni-note">No limitations are recorded.</p>}
      </section>
    </>
  );
}
