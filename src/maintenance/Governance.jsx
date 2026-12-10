// Governance actions used by the inventory pages: review of possible duplicates, resolution of import issues and
// audited corrections of an equipment record. Nothing is merged, and an original source value is never overwritten.
import React, { useState } from "react";
import { correctAsset, getAssetHistory, getMatchCandidates, resolveIssue, reviewMatchCandidate, useActingUser } from "./maintenanceApi.js";
import { Badge, LoadState, Pager, Select, fmt, useLoad, words } from "../inventory/ui.jsx";
import { Form, Prov, SearchBox, canAct, moment, useAction, useSearch } from "./mui.jsx";

const OUTCOME = { confirmed_duplicate: ["bad", "Confirmed duplicate"], confirmed_distinct: ["ok", "Confirmed distinct"], possible_duplicate: ["warn", "Possible duplicate — review required"], insufficient_information: ["neutral", "Insufficient information"] };

function AssetSide({ a, onOpenAsset }) {
  if (!a) return <span className="ni-missing">No comparable record</span>;
  const specs = Object.entries(a.specifications || {}).filter(([, v]) => v !== null && v !== "").slice(0, 3).map(([k, v]) => `${words(k)} ${v}`).join(" · ");
  return (
    <span className="mm-asset">
      <span className="mm-meta">{onOpenAsset ? <button type="button" className="link-button" onClick={() => onOpenAsset(a.id)}>{a.asset_ref}</button> : a.asset_ref}<Prov value={a.provenance} /></span>
      <small>{[a.equipment_type?.name || a.equipment_type, a.manufacturer, a.model, a.serial_number && `S/N ${a.serial_number}`, specs].filter(Boolean).join(" · ") || "No identifying detail recorded"}</small>
    </span>
  );
}

// Equipment records that could describe the same physical equipment, each with the rule that paired them.
export function DuplicateReview({ onOpenSite, onOpenAsset }) {
  const user = useActingUser();
  const admin = canAct(user);
  const search = useSearch(() => setPage(1));
  const [outcome, setOutcome] = useState("possible_duplicate");
  const [page, setPage] = useState(1);
  const [version, setVersion] = useState(0);
  const [reviewing, setReviewing] = useState(null);
  const { data, error, loading } = useLoad(() => getMatchCandidates({ outcome, q: search.q, page }), [outcome, search.q, page, version]);
  const action = useAction(() => { setReviewing(null); setVersion((v) => v + 1); });
  const rows = data?.items || [];
  return (
    <section className="card">
      <div className="card-head"><div><h2>Duplicate resolution</h2><p>Records that share a site and an equipment type are listed for review. Sharing a site and a type does not prove they are the same equipment, so nothing is merged automatically.</p></div></div>
      {data && (
        <div className="mm-pill-row">
          {Object.entries(data.summary).map(([code, count]) => (
            <button key={code} type="button" className={`button button-sm ${outcome === code ? "button-primary" : "button-outline"}`} onClick={() => { setOutcome(code); setPage(1); }}>{OUTCOME[code]?.[1] || words(code)} · {fmt(count)}</button>
          ))}
          <button type="button" className={`button button-sm ${outcome === "" ? "button-primary" : "button-outline"}`} onClick={() => { setOutcome(""); setPage(1); }}>All · {fmt(data.total)}</button>
        </div>
      )}
      <div className="ni-toolbar"><SearchBox search={search} placeholder="Search by Site ID, site name or asset reference" /></div>
      <LoadState error={error} loading={loading}>
        {data && (
          <>
            <p className="ni-note">{data.note} {fmt(data.reviewed)} of {fmt(data.total)} have been reviewed by a person.</p>
            <div className="table-scroll">
              <table className="results-table ni-table mm-check">
                <thead><tr><th>Site</th><th>Record</th><th>Compared with</th><th>Why they were paired</th><th>Outcome</th><th /></tr></thead>
                <tbody>
                  {rows.map((c) => (
                    <tr key={c.id}>
                      <td><button type="button" className="link-button" onClick={() => onOpenSite(c.site.id)}>{c.site.site_id}</button><small className="mm-table-note"> {c.site.name}</small></td>
                      <td><AssetSide a={c.asset} onOpenAsset={onOpenAsset} /></td>
                      <td><AssetSide a={c.candidate} onOpenAsset={onOpenAsset} /></td>
                      <td className="mm-param">{c.basis || words(c.rule)}</td>
                      <td><Badge tone={OUTCOME[c.outcome]?.[0] || "neutral"}>{OUTCOME[c.outcome]?.[1] || words(c.outcome)}</Badge>
                        {c.reviewed_by && <small className="mm-table-note"> {c.reviewed_by} · {moment(c.reviewed_at)}{c.evidence_type ? ` · ${words(c.evidence_type)}: ${c.evidence_reference}` : ""}</small>}</td>
                      <td>{admin && c.candidate ? <button type="button" className="link-button" onClick={() => { action.clear(); setReviewing(c); }}>Review</button> : null}</td>
                    </tr>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={6} className="empty-row">No record with this outcome matches.</td></tr>}
                </tbody>
              </table>
            </div>
            <Pager data={data} noun="comparisons" setPage={setPage} />
            {!admin && <p className="ni-note">An administrator records the outcome of a review (choose who is acting under Maintenance Management).</p>}
            {reviewing && (
              <Form key={reviewing.id} title={`Review ${reviewing.asset.asset_ref} against ${reviewing.candidate.asset_ref}`} busy={action.busy} error={action.error} submit="Record outcome" onCancel={() => setReviewing(null)}
                note="A confirmed duplicate needs identifying evidence: a verified asset identifier, a serial number, a physical verification or a source document. The two records stay as they are; the outcome only stops double counting from being assumed."
                fields={[{ name: "outcome", label: "Outcome", type: "select", required: true, placeholder: "Choose", options: ["confirmed_distinct", "confirmed_duplicate", "possible_duplicate"].map((o) => ({ value: o, label: OUTCOME[o][1] })) },
                  { name: "evidence_type", label: "Evidence", type: "select", placeholder: "None", options: data.evidence_types.filter(Boolean) }, { name: "evidence_reference", label: "Evidence reference (identifier, serial number, visit or document)", wide: true },
                  { name: "note", label: "Note (required for a distinct outcome)", wide: true }]}
                onSubmit={(body) => action.run(() => reviewMatchCandidate(reviewing.id, body))} />
            )}
          </>
        )}
      </LoadState>
    </section>
  );
}

// Closes an import issue with the reason. Shown on a row of the issue list to a manager or an administrator.
export function IssueResolve({ issue, onResolved }) {
  const user = useActingUser();
  const [open, setOpen] = useState(false);
  const action = useAction(() => { setOpen(false); onResolved(); });
  if (!canAct(user, "manager")) return null;
  if (!open) return <button type="button" className="link-button" onClick={() => setOpen(true)}>Resolve</button>;
  return (
    <Form busy={action.busy} error={action.error} submit="Record" onCancel={() => setOpen(false)} initial={{ status: "resolved" }}
      fields={[{ name: "status", label: "Decision", type: "select", required: true, options: [{ value: "resolved", label: "Resolved" }, { value: "ignored", label: "No action needed" }] }, { name: "resolution", label: "What was decided, and on what basis", required: true, wide: true }]}
      onSubmit={(body) => action.run(() => resolveIssue(issue.id, body))} />
  );
}

const STATUS = ["planned", "in_service", "standby", "faulty", "out_of_service", "decommissioned", "unknown"];
const CONDITION = ["good", "fair", "poor", "critical", "unknown"];

// Correction of a source inventory record by an administrator, with the reason and where the information came from.
// The imported source cells stay as they are and the record is not marked verified.
export function AssetCorrection({ asset, onChanged }) {
  const user = useActingUser();
  const [open, setOpen] = useState(false);
  const [version, setVersion] = useState(0);
  const history = useLoad(() => getAssetHistory(asset.id), [asset.id, version]).data?.items || [];
  const action = useAction(() => { setOpen(false); setVersion((v) => v + 1); onChanged(); });
  const editable = canAct(user) && asset.provenance !== "demonstration";
  return (
    <div className="mm-section">
      <div className="mm-section-head"><h3>Corrections to this record</h3>{editable && <button type="button" className="link-button" onClick={() => { action.clear(); setOpen(!open); }}>Record a correction</button>}</div>
      {open && (
        <Form busy={action.busy} error={action.error} submit="Save correction" onCancel={() => setOpen(false)}
          initial={{ manufacturer: asset.manufacturer || "", model: asset.model || "", serial_number: asset.serial_number || "", installed_on: asset.installed_on || "", status: asset.status || "", condition: asset.condition || "" }}
          note="Enter only what a reliable source states. The original source cells are kept, the change is recorded with your name, and the record stays not verified until it is verified separately."
          fields={[{ name: "manufacturer", label: "Manufacturer" }, { name: "model", label: "Model" }, { name: "serial_number", label: "Serial number" }, { name: "installed_on", label: "Installation date", type: "date" },
            { name: "status", label: "Operational status", type: "select", options: STATUS, placeholder: "Not stated" }, { name: "condition", label: "Condition", type: "select", options: CONDITION, placeholder: "Not stated" },
            { name: "information_source", label: "Where the information comes from", required: true, wide: true, placeholder: "For example: nameplate photograph from the site visit of 3 December" }, { name: "reason", label: "Reason for the correction", required: true, wide: true }]}
          onSubmit={(body) => action.run(() => correctAsset(asset.id, body))} />
      )}
      {history.length === 0
        ? <p className="ni-note">{asset.provenance === "demonstration" ? "Corrections apply to records imported from operator source files. This record comes from the demonstration dataset." : "No correction has been recorded. The values shown are those of the source."}</p>
        : (
          <ul className="mm-history">
            {history.map((e) => (
              <li key={e.id}>
                <b>{Object.entries(e.details?.changes || {}).map(([field, [before, after]]) => `${words(field)}: ${before ?? "not stated"} → ${after ?? "not stated"}`).join("; ") || words(e.action)}</b>
                <span className="mm-who"> · {e.user} · {moment(e.at)}</span>
                <p>{e.comment || e.details?.reason}{e.details?.information_source ? ` · source: ${e.details.information_source}` : ""}</p>
              </li>
            ))}
          </ul>
        )}
    </div>
  );
}
