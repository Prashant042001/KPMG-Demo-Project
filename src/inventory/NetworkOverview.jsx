// Network Overview: totals, map and distributions of the stored inventory. Every figure is queried from the database
// and counts actual records only. A bar opens the records behind it in the Site Repository or the Equipment Register.
import React from "react";
import { ArrowRight, Boxes, Building2, Factory, Layers, Map as MapIcon, MapPinned, RadioTower, ShieldAlert, Zap } from "lucide-react";
import { getOverview, getSiteMap } from "./inventoryApi.js";
import NetworkMap from "./NetworkMap.jsx";
import { Bars, Kpi, LoadState, fmt, useLoad } from "./ui.jsx";

const UNSTATED = "Not stated in the source";

function Card({ icon: Icon, title, sub, wide, children }) {
  return (
    <section className={`card ${wide ? "ni-wide" : ""}`}>
      <div className="card-head"><div><h2><Icon size={15} /> {title}</h2><p>{sub}</p></div></div>
      {children}
    </section>
  );
}

export default function NetworkOverview({ go, open, onOpenSite }) {
  const { data, error, loading } = useLoad(() => getOverview(), []);
  const map = useLoad(() => getSiteMap(), []);
  if (!data) return <LoadState loading={loading} error={error} />;

  const { sites, assets, issues, antennas, manufacturers } = data;
  if (sites.total === 0) {
    return (
      <div className="empty-state">
        <b>No inventory has been loaded</b>
        <p>Sites and equipment appear here after an inventory import has been run on the backend.</p>
      </div>
    );
  }
  const operators = data.operators.map((o) => o.name).join(", ");
  const recorded = data.equipment_types.filter((t) => t.assets > 0);
  const noSource = data.equipment_types.filter((t) => t.assets === 0).map((t) => t.name);
  // A value the source does not state is shown as such, and is not a filter.
  const stated = (rows, key, filter) => rows.map((r) => ({
    label: r[key] ?? UNSTATED, value: r.sites, inert: r[key] === null, filter: { [filter]: r[key] }
  }));

  return (
    <>
      <div className="kpi-row is-card">
        <Kpi label="Sites" value={fmt(sites.total)} sub={`${fmt(sites.regions)} regions · ${operators}`} />
        <Kpi label="Equipment Records" value={fmt(assets.records)} sub={`${fmt(assets.verified)} verified on site · ${fmt(assets.total)} from operator source files`} />
        <Kpi label="Sites with equipment in the source files" value={fmt(sites.with_equipment)} sub={`${fmt(sites.without_equipment)} without`} />
        <Kpi label="Antennas reported" value={fmt(antennas.reported)} sub={`site figures at ${fmt(antennas.sites_reporting)} sites`} />
        <Kpi label="Manufacturers recorded" value={fmt(manufacturers.distinct)} sub={`on ${fmt(manufacturers.assets)} of ${fmt(assets.total)} source-file records`} />
        <Kpi label="Issues needing a decision" value={fmt(issues.review)} tone={issues.review ? "warn" : "ok"} sub={`${fmt(issues.notice)} notices`} />
      </div>

      <div className="ni-grid">
        <Card icon={MapIcon} title="Network map" wide
          sub="Every site with usable coordinates, coloured by the technologies it carries. Select a point to open the site.">
          <LoadState loading={map.loading} error={map.error}>
            {map.data && (
              <>
                <NetworkMap points={map.data.points} onSelect={onOpenSite} large />
                <p className="ni-note">
                  {fmt(map.data.mapped)} of {fmt(map.data.matching)} sites are placed.
                  {map.data.not_mapped > 0 && ` ${fmt(map.data.not_mapped)} have no usable coordinates and are not shown.`}
                  {data.coordinates.corrected > 0 && ` ${fmt(data.coordinates.corrected)} positions use corrected coordinates; the source values are kept on each site.`}
                </p>
              </>
            )}
          </LoadState>
        </Card>

        <Card icon={RadioTower} title="Technology" sub="Sites carrying each technology. A site can carry several.">
          <Bars rows={data.technologies.map((t) => ({ label: t.technology, value: t.sites }))} unit="technologies"
            onSelect={(r) => open("sites", { technology: r.label })} />
        </Card>

        <Card icon={MapPinned} title="Region" sub="Sites in each region, largest first.">
          <Bars rows={stated(data.regions, "region", "region")} unit="regions" limit={8} onSelect={(r) => open("sites", r.filter)} />
        </Card>

        <Card icon={Layers} title="Infrastructure category" sub="Equipment assets in each category.">
          <Bars rows={data.categories.map((c) => ({ label: c.name, value: c.assets, code: c.code }))} unit="categories"
            onSelect={(r) => open("equipment", { category: r.code })} />
        </Card>

        <Card icon={Boxes} title="Equipment type" sub="Assets of each type that has records.">
          <Bars rows={recorded.map((t) => ({ label: t.name, value: t.assets, code: t.code }))} unit="equipment types"
            onSelect={(r) => open("equipment", { equipmentType: r.code })} />
          {noSource.length > 0 && (
            <p className="ni-note">No source data for: {noSource.join(", ")}. This does not mean the network has none.</p>
          )}
        </Card>

        <Card icon={Building2} title="Equipment coverage" sub={`Sites that hold at least one record of each type, of ${fmt(sites.total)} sites.`}>
          <Bars rows={data.coverage.filter((c) => c.sites > 0).map((c) => ({ label: c.name, value: c.sites, code: c.code }))} unit="equipment types"
            onSelect={(r) => open("equipment", { equipmentType: r.code })} />
        </Card>

        <Card icon={Factory} title="Manufacturer" sub={`Makes recorded on ${fmt(manufacturers.assets)} assets. The others have no make in the source.`}>
          <Bars rows={manufacturers.items.map((m) => ({ label: m.manufacturer, value: m.assets }))} unit="manufacturers" limit={8}
            onSelect={(r) => open("equipment", { manufacturer: r.label })} />
        </Card>

        <Card icon={Zap} title="Site type and power" sub="As stated for each site in the equipment source.">
          <div className="ni-pair">
            <div>
              <p className="ni-sub">Site type</p>
              <Bars rows={stated(data.site_types, "site_type", "siteType")} unit="site types" onSelect={(r) => open("sites", r.filter)} />
            </div>
            <div>
              <p className="ni-sub">Power source</p>
              <Bars rows={stated(data.power_sources, "power_source", "powerSource")} unit="power sources" onSelect={(r) => open("sites", r.filter)} />
              <p className="ni-sub" style={{ marginTop: 12 }}>Maintenance zone</p>
              <Bars rows={stated(data.maintenance_zones, "maintenance_zone", "maintenanceZone")} unit="zones" onSelect={(r) => open("sites", r.filter)} />
            </div>
          </div>
        </Card>

        <Card icon={ShieldAlert} title="Data quality" sub="What still needs attention before the data is relied on.">
          <Bars rows={[
            { label: "Issues needing a decision", value: issues.review },
            { label: "Notices", value: issues.notice },
            { label: "Unverified sites", value: sites.unverified },
            { label: "Equipment records not verified", value: assets.records - assets.verified },
            { label: "Sites without equipment records", value: sites.without_equipment },
            { label: "Sites with corrected coordinates", value: data.coordinates.corrected },
            { label: "Sites without usable coordinates", value: sites.total - sites.with_coordinates }
          ]} />
          <div className="ni-toolbar">
            <button type="button" className="button button-outline button-sm" onClick={() => go("quality")}>Open data quality <ArrowRight size={13} /></button>
            <button type="button" className="button button-outline button-sm" onClick={() => open("sites", { hasEquipment: "false" })}>Sites without equipment records <ArrowRight size={13} /></button>
          </div>
        </Card>
      </div>
    </>
  );
}
