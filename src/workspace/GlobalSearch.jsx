// Global search in the top bar: sites, equipment and work orders from the database, and payment records of the
// current master data run (vendor, account, invoice reference). Each result opens the record in its module.
import React, { useEffect, useRef, useState } from "react";
import { Boxes, Database, Loader2, RadioTower, Search, Wrench, X } from "lucide-react";
import { getRecords } from "../api.js";
import { getAssets, getSites } from "../inventory/inventoryApi.js";
import { getWorkOrders } from "../maintenance/maintenanceApi.js";

const settle = (promise) => promise.then((value) => value, () => null);

export default function GlobalSearch({ nav, job, go }) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [state, setState] = useState({ q: "", loading: false, sites: null, assets: null, orders: null, records: null });
  const box = useRef(null);
  const jobId = job?.status === "completed" ? job.job_id : null;

  useEffect(() => {
    const q = text.trim();
    if (q.length < 2) {
      setState({ q: "", loading: false, sites: null, assets: null, orders: null, records: null });
      return undefined;
    }
    let live = true;
    setState((s) => ({ ...s, loading: true }));
    const timer = setTimeout(async () => {
      const [sites, assets, orders, records] = await Promise.all([
        settle(getSites({ q, pageSize: 5 })), settle(getAssets({ q, pageSize: 5 })), settle(getWorkOrders({ q, pageSize: 5 })),
        jobId ? settle(getRecords(jobId, { q, pageSize: 1 })) : Promise.resolve(null)
      ]);
      if (live) setState({ q, loading: false, sites, assets, orders, records });
    }, 300);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [text, jobId]);

  useEffect(() => {
    const away = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);

  const pick = (run) => () => {
    setOpen(false);
    setText("");
    run();
  };
  const { q, loading, sites, assets, orders, records } = state;
  const found = (sites?.items.length || 0) + (assets?.items.length || 0) + (orders?.items.length || 0) + (records?.matching_rows || 0);
  const unreachable = q && !loading && sites === null && assets === null && orders === null;

  return (
    <div className="ws-search" ref={box} onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      <div className="search-box">
        {loading ? <Loader2 size={14} className="spin" /> : <Search size={14} />}
        <input value={text} onChange={(e) => { setText(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)} maxLength={80}
          placeholder="Search sites, equipment, work orders, vendors" aria-label="Search KNOT" />
        {text && <button type="button" onClick={() => setText("")} aria-label="Clear search"><X size={13} /></button>}
      </div>
      {open && text.trim().length >= 2 && (
        <div className="ws-search-panel" role="listbox" aria-label="Search results">
          {unreachable && <p className="ws-search-note">The backend is not reachable, so nothing can be searched.</p>}
          {q && !loading && !unreachable && found === 0 && <p className="ws-search-note">Nothing matches "{q}" in sites, equipment, work orders{jobId ? " or payment records" : ""}.</p>}
          {sites?.items.length > 0 && <p className="ws-search-group">Sites · {sites.matching.toLocaleString()}</p>}
          {sites?.items.map((s) => (
            <button key={`s${s.id}`} type="button" className="ws-search-item" onClick={pick(() => nav.openSite(s.id))}>
              <RadioTower size={14} /><b>{s.site_id}</b><span>{s.name || "Unnamed site"}</span><small>{s.region || ""}</small>
            </button>
          ))}
          {assets?.items.length > 0 && <p className="ws-search-group">Equipment · {assets.matching.toLocaleString()}</p>}
          {assets?.items.map((a) => (
            <button key={`a${a.id}`} type="button" className="ws-search-item" onClick={pick(() => nav.openAsset(a.id))}>
              <Boxes size={14} /><b>{a.asset_ref}</b><span>{a.equipment_type.name} · site {a.site.site_id}</span><small>{a.site.region || ""}</small>
            </button>
          ))}
          {orders?.items.length > 0 && <p className="ws-search-group">Work orders · {orders.matching.toLocaleString()}</p>}
          {orders?.items.map((w) => (
            <button key={`w${w.id}`} type="button" className="ws-search-item" onClick={pick(() => nav.openWorkOrder(w.id))}>
              <Wrench size={14} /><b>{w.reference}</b><span>site {w.site.site_id}{w.asset ? ` · ${w.asset.equipment_type.name}` : ""}</span><small>{w.planned_date || ""}</small>
            </button>
          ))}
          {records?.matching_rows > 0 && (
            <>
              <p className="ws-search-group">Payment records · {records.matching_rows.toLocaleString()}</p>
              <button type="button" className="ws-search-item" onClick={pick(() => go("master"))}>
                <Database size={14} /><b>{records.matching_rows.toLocaleString()} payment records</b><span>match by vendor, account or reference</span><small>Open Master Data</small>
              </button>
            </>
          )}
          {q && !loading && !unreachable && !jobId && <p className="ws-search-note">Vendors, payments and invoice references can be searched once master data has been built in this session.</p>}
        </div>
      )}
    </div>
  );
}
