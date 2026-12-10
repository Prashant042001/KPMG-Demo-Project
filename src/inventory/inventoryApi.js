// REST client of the Site & Infrastructure Explorer (read-only /api/inventory endpoints, see backend/README.md).
// Lists are paged, filtered and searched by the backend: the browser only ever holds one page.
import { API_BASE } from "../api.js";

// Query string from an object, leaving out empty values.
function query(params) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== "" && value !== null && value !== undefined) search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : "";
}

async function get(path, search = "") {
  const res = await fetch(`${API_BASE}/api/inventory${path}${search}`);
  let body = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const err = new Error(body?.message || `Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return body;
}

export const getOverview = (operator = "") => get("/overview", query({ operator: operator }));

export const getOptions = (operator = "") => get("/options", query({ operator: operator }));

// The site filters are shared by the list and the map.
export const getSites = (f = {}) => get("/sites", query({ q: f.q, region: f.region, technology: f.technology, site_type: f.siteType, structure_type: f.structureType, power_source: f.powerSource, maintenance_zone: f.maintenanceZone, has_equipment: f.hasEquipment, verified: f.verified, coordinate_status: f.coordinateStatus, sort: f.sort || "site_id", order: f.order || "asc", page: f.page || 1, page_size: f.pageSize || 25 }));

export const getSiteMap = (f = {}) => get("/map", query({ q: f.q, region: f.region, technology: f.technology, site_type: f.siteType, structure_type: f.structureType, power_source: f.powerSource, maintenance_zone: f.maintenanceZone, has_equipment: f.hasEquipment, verified: f.verified, coordinate_status: f.coordinateStatus }));

// Equipment register: source inventory records and demonstration assets, each row marked with its provenance.
export const getAssets = (f = {}) => get("/assets", query({ q: f.q, category: f.category, equipment_type: f.equipmentType, manufacturer: f.manufacturer, region: f.region, status: f.status, has_manufacturer: f.hasManufacturer, has_specifications: f.hasSpecifications, record_type: f.recordType, sort: f.sort || "site_id", order: f.order || "asc", page: f.page || 1, page_size: f.pageSize || 25 }));

export const getSite = (id) => get(`/sites/${encodeURIComponent(id)}`);

export const getSiteAssets = (id, { category = "", recordType = "", page = 1, pageSize = 50 } = {}) =>
  get(`/sites/${encodeURIComponent(id)}/assets`, query({ category: category, record_type: recordType, page: page, page_size: pageSize }));

export const getAsset = (id) => get(`/assets/${encodeURIComponent(id)}`);

export const getIssues = (f = {}) => get("/issues", query({ severity: f.severity, code: f.code, site_id: f.siteId, region: f.region, q: f.q, page: f.page || 1, page_size: f.pageSize || 25 }));

export const getDataQuality = (operator = "") => get("/data-quality", query({ operator: operator }));
