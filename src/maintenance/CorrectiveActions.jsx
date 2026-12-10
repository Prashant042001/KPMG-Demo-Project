// Corrective Actions: the tracker across all defects. Progress, completion and verification are recorded on each action.
import React from "react";
import { getActions, getOptions, useActingUser } from "./maintenanceApi.js";
import { LoadState, Pager, Select, useLoad } from "../inventory/ui.jsx";
import { CommonFilters, Composition, SearchBox, Severity, stateLabel } from "./mui.jsx";
import { useList } from "./lists.jsx";
import { ActionRow } from "./Defects.jsx";

const EMPTY = { region: "", equipmentType: "", recordType: "", state: "", overdue: "", technicianId: "", siteId: "", assetId: "" };

export default function CorrectiveActions({ nav, preset, onPresetUsed }) {
  const user = useActingUser();
  const list = useList(EMPTY, "target_date", "asc", preset, onPresetUsed);
  const options = useLoad(() => getOptions(), []).data;
  const { data, error, loading } = useLoad(() => getActions(list.params), list.deps);
  const rows = data?.items || [];
  return (
    <section className="card">
      <div className="ni-toolbar"><SearchBox search={list.search} placeholder="Search by action, defect, Site ID or equipment" /></div>
      <div className="ni-toolbar">
        <Select value={list.filters.state} onChange={list.set("state")} label="Status">
          <option value="">Any status</option>
          {(options?.states.corrective_action || []).map((s) => <option key={s} value={s}>{stateLabel(s)}</option>)}
        </Select>
        <Select value={list.filters.overdue} onChange={list.set("overdue")} label="Target date">
          <option value="">Any target date</option><option value="true">Past the target date</option><option value="false">Within the target date</option>
        </Select>
        <Select value={list.filters.technicianId} onChange={list.set("technicianId")} label="Responsible technician">
          <option value="">Any technician</option>
          {(options?.technicians || []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </Select>
        <Select value={`${list.sorting.sort}:${list.sorting.order}`} onChange={(v) => list.sortBy(...v.split(":"))} label="Order">
          <option value="target_date:asc">Earliest target date first</option><option value="target_date:desc">Latest target date first</option><option value="id:desc">Newest first</option>
        </Select>
        <CommonFilters options={options} filters={list.filters} set={list.set} />
        {list.filtered && <button type="button" className="link-button" onClick={list.clear}>Clear filters</button>}
      </div>
      <LoadState error={error} loading={loading}>
        {data && (
          <>
            {data.reference_date && <p className="ni-note">An action is past its target date when the date is before the reference date {data.reference_date} and the action is not completed.</p>}
            {rows.map((a) => (
              <ActionRow key={a.id} a={a} user={user} onChanged={list.reload} context={(
                <span className="mm-meta mm-table-note">
                  Defect <button type="button" className="link-button" onClick={() => nav.openDefect(a.defect.id)}>{a.defect.reference}</button><Severity value={a.defect.severity} />
                  <span>{a.defect.description}</span> · site <button type="button" className="link-button" onClick={() => nav.openSite(a.site.id)}>{a.site.site_id}</button>
                  {a.asset && <> · <button type="button" className="link-button" onClick={() => nav.openAsset(a.asset.id)}>{a.asset.equipment_type.name} {a.asset.asset_ref}</button></>}
                </span>
              )} />
            ))}
            {rows.length === 0 && <p className="empty-row ni-note">No corrective action matches the current search and filters.</p>}
            <Pager data={data} total={data.total} noun="corrective actions" setPage={list.setPage} pageSize={list.pageSize} setPageSize={list.setPageSize} />
            <Composition value={data.composition} noun="corrective actions" />
          </>
        )}
      </LoadState>
    </section>
  );
}
