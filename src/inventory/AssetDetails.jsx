// Equipment Details: one asset with the specification attributes its equipment type defines.
// A value the source does not state is shown as "Not available in source"; nothing is filled in.
import React from "react";
import { Wrench, X } from "lucide-react";
import { getAsset } from "./inventoryApi.js";
import { LoadState, Missing, SourceRef, Value, Verified, useLoad, words } from "./ui.jsx";

function Rows({ rows }) {
  return (
    <table className="kv-table">
      <tbody>{rows.map(([label, value]) => <tr key={label}><th>{label}</th><td>{value}</td></tr>)}</tbody>
    </table>
  );
}

export default function AssetDetails({ assetId, onClose }) {
  const { data: asset, error, loading } = useLoad(() => getAsset(assetId), [assetId]);

  return (
    <section className="card ni-asset" aria-label="Equipment details">
      <div className="card-head">
        <div>
          <h2><Wrench size={15} /> {asset ? `${asset.equipment_type.name} · ${asset.asset_code}` : "Equipment details"}</h2>
          {asset && <p>{asset.category.name}</p>}
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close equipment details"><X size={15} /></button>
      </div>

      <LoadState error={error} loading={loading}>
        {asset && (
          <div className="ni-split">
            <div>
              <Rows rows={[
                ["Equipment type", asset.equipment_type.name],
                ["Asset code", asset.asset_code],
                ["Manufacturer", <Value value={asset.manufacturer} />],
                ["Model", <Value value={asset.model} />],
                ["Serial number", <Value value={asset.serial_number} />],
                ["Installation date", <Value value={asset.installed_on} />],
                ["Status", asset.status ? words(asset.status) : <Missing />],
                ["Condition", asset.condition ? words(asset.condition) : <Missing />],
                ["Technologies served", asset.technologies.length ? asset.technologies.join(", ") : <Missing />],
                ["Site", `${asset.site.name || "Unnamed site"} (Site ID ${asset.site.site_id})`],
                ["Source", <SourceRef source={asset.source} />],
                ["Verification", <Verified verified={asset.verification.is_verified} />]
              ]} />
            </div>
            <div>
              <Rows rows={asset.specifications.length
                ? asset.specifications.map((s) => [s.label, <Value value={s.value} unit={s.unit} />])
                : [["Technical specifications", <Missing text="No specification attributes are defined for this equipment type" />]]} />
              <p className="ni-note">
                {asset.specifications_recorded} of {asset.specifications_defined} technical specifications are recorded. The others are not stated in the source.
              </p>
              {Object.keys(asset.source.values).length > 0 && (
                <details className="ni-details">
                  <summary>Source cells as written</summary>
                  <Rows rows={Object.entries(asset.source.values).flatMap(([where, cells]) =>
                    Object.entries(cells && typeof cells === "object" ? cells : { value: cells }).map(([key, value]) => [`${where} · ${key}`, <Value value={value} />]))} />
                </details>
              )}
            </div>
          </div>
        )}
      </LoadState>
    </section>
  );
}
