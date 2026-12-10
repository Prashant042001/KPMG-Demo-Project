// Equipment Details: one asset with the specification attributes its equipment type defines.
// Values the source states are shown; those it does not state are named once underneath. Nothing is filled in.
// Below: the maintenance of the asset, and corrections an administrator has recorded with their source.
import React, { useState } from "react";
import { ArrowRight, Wrench, X } from "lucide-react";
import { getAsset } from "./inventoryApi.js";
import { Badge, FieldRows, LoadState, SourceRef, Value, Verified, useLoad, words } from "./ui.jsx";
import { AssetMaintenance } from "../maintenance/MaintenancePanel.jsx";
import { AssetCorrection } from "../maintenance/Governance.jsx";

export default function AssetDetails({ assetId, onClose, onOpenSite, maintenance }) {
  const [version, setVersion] = useState(0);
  const { data: asset, error, loading } = useLoad(() => getAsset(assetId), [assetId, version]);
  const demonstration = asset?.provenance === "demonstration";
  // The date when the source gives one, otherwise the year it states on its own.
  const installed = asset && (asset.installed_on || (asset.installation_year ? `${asset.installation_year} (year only in the source)` : null));
  const recorded = asset ? asset.specifications.filter((s) => s.value !== null && s.value !== undefined && s.value !== "") : [];

  return (
    <section className="card ni-asset" aria-label="Equipment details">
      <div className="card-head">
        <div>
          <h2><Wrench size={15} /> {asset ? `${asset.equipment_type.name} · ${asset.asset_code}` : "Equipment details"}</h2>
          {asset && <p>{asset.category.name} · {asset.site.name || "Unnamed site"} (Site ID {asset.site.site_id})</p>}
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close equipment details"><X size={15} /></button>
      </div>

      <LoadState error={error} loading={loading}>
        {asset && (
          <div className="ni-split">
            <div>
              <FieldRows rows={[
                ["Asset reference", asset.asset_ref],
                ["Equipment type", asset.equipment_type.name],
                ["Asset code", asset.asset_code],
                ["Manufacturer", asset.manufacturer],
                ["Model", asset.model],
                ["Serial number", asset.serial_number],
                ["Installation date", installed],
                ["Status", asset.status && words(asset.status)],
                ["Condition", asset.condition && words(asset.condition)],
                ["Technologies served", asset.technologies, asset.technologies.join(", ")],
                ["Site", asset.site.site_id, `${asset.site.name || "Unnamed site"} (Site ID ${asset.site.site_id})`],
                ["Region", asset.site.region],
                ["Source", asset.source.file, <SourceRef source={asset.source} />],
                ["Verification", "shown", <Verified verified={asset.verification?.is_verified === true} />],
                ["Record source", "shown", <span className="mm-source">{demonstration ? "Demonstration dataset · not verified on site" : "Operator source files"}</span>]
              ]} />
              {onOpenSite && (
                <button type="button" className="button button-outline button-sm" onClick={() => onOpenSite(asset.site.id)}>
                  Open the site <ArrowRight size={13} />
                </button>
              )}
            </div>
            <div>
              {asset.specifications.length === 0
                ? <p className="ni-note">No specification attributes are defined for this equipment type.</p>
                : (
                  <>
                    <p className="ni-sub">Technical specifications</p>
                    <FieldRows rows={asset.specifications.map((s) => [s.label, s.value, <Value value={s.value} unit={s.unit} />])} />
                    <p className="ni-note">
                      {recorded.length} of {asset.specifications_defined} technical specifications are recorded.
                    </p>
                  </>
                )}
              {Object.keys(asset.source.values).length > 0 && (
                <details className="ni-details">
                  <summary>Source cells as written</summary>
                  <table className="kv-table">
                    <tbody>
                      {Object.entries(asset.source.values).flatMap(([where, cells]) =>
                        Object.entries(cells && typeof cells === "object" ? cells : { value: cells }).map(([key, value]) => (
                          <tr key={`${where} ${key}`}><th>{where} · {key}</th><td><Value value={value} /></td></tr>
                        )))}
                    </tbody>
                  </table>
                </details>
              )}
            </div>
          </div>
        )}
        {asset && <AssetMaintenance assetId={asset.id} nav={maintenance} />}
        {asset && <AssetCorrection asset={asset} onChanged={() => setVersion((v) => v + 1)} />}
      </LoadState>
    </section>
  );
}
