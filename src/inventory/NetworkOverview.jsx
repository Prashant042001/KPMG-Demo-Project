// Network Overview: totals and distributions of the stored inventory. Every figure is queried from the database.
import React from "react";
import { ArrowRight, Boxes, Layers, RadioTower, ShieldAlert } from "lucide-react";
import { getOverview } from "./inventoryApi.js";
import { Bars, Kpi, LoadState, fmt, useLoad } from "./ui.jsx";

export default function NetworkOverview({ go }) {
  const { data, error, loading } = useLoad(() => getOverview(), []);
  if (!data) return <LoadState loading={loading} error={error} />;

  const { sites, assets, issues } = data;
  if (sites.total === 0) {
    return (
      <div className="empty-state">
        <b>No inventory has been loaded</b>
        <p>Sites and equipment appear here after an inventory import has been run on the backend.</p>
      </div>
    );
  }
  const operators = data.operators.map((o) => o.name).join(", ");

  return (
    <>
      <div className="kpi-row is-card">
        <Kpi label="Sites" value={fmt(sites.total)} sub={`${fmt(sites.regions)} regions · ${operators}`} />
        <Kpi label="Equipment assets" value={fmt(assets.total)} sub={`at ${fmt(sites.with_equipment)} sites`} />
        <Kpi label="Sites with equipment records" value={fmt(sites.with_equipment)} sub={`${fmt(sites.without_equipment)} without`} />
        <Kpi label="Issues needing a decision" value={fmt(issues.review)} tone={issues.review ? "warn" : "ok"} sub={`${fmt(issues.notice)} notices`} />
        <Kpi label="Unverified sites" value={fmt(sites.unverified)} sub={`of ${fmt(sites.total)}`} />
        <Kpi label="Unverified assets" value={fmt(assets.unverified)} sub={`of ${fmt(assets.total)}`} />
      </div>

      <div className="ni-grid">
        <section className="card">
          <div className="card-head"><div><h2><RadioTower size={15} /> Technology</h2><p>Sites carrying each technology. A site can carry several.</p></div></div>
          <Bars rows={data.technologies.map((t) => ({ label: t.technology, value: t.sites }))} unit="technologies" />
        </section>

        <section className="card">
          <div className="card-head"><div><h2><Layers size={15} /> Infrastructure category</h2><p>Equipment assets in each category.</p></div></div>
          <Bars rows={data.categories.map((c) => ({ label: c.name, value: c.assets }))} unit="categories" />
        </section>

        <section className="card">
          <div className="card-head"><div><h2><Boxes size={15} /> Equipment type</h2><p>Assets of each type. Types with no records have no source data yet.</p></div></div>
          <Bars rows={data.equipment_types.map((t) => ({ label: t.name, value: t.assets }))} emptyNote="No records" unit="equipment types" />
        </section>

        <section className="card">
          <div className="card-head"><div><h2><ShieldAlert size={15} /> Data quality</h2><p>What still needs attention before the data is relied on.</p></div></div>
          <Bars rows={[
            { label: "Issues needing a decision", value: issues.review },
            { label: "Notices", value: issues.notice },
            { label: "Sites without equipment records", value: sites.without_equipment },
            { label: "Sites with corrected coordinates", value: data.coordinates.corrected },
            { label: "Sites without usable coordinates", value: sites.total - sites.with_coordinates }
          ]} />
          <div className="ni-toolbar">
            <button type="button" className="button button-outline button-sm" onClick={() => go("quality")}>Open data quality <ArrowRight size={13} /></button>
            <button type="button" className="button button-outline button-sm" onClick={() => go("sites")}>Open site repository <ArrowRight size={13} /></button>
          </div>
        </section>
      </div>
    </>
  );
}
