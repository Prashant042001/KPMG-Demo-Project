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

export const getSites = ({
  q = "", region = "", technology = "", siteType = "", hasEquipment = "", verified = "", coordinateStatus = "",
  sort = "site_id", order = "asc", page = 1, pageSize = 25
} = {}) => get("/sites", query({ q: q, region: region, technology: technology, site_type: siteType, has_equipment: hasEquipment, verified: verified, coordinate_status: coordinateStatus, sort: sort, order: order, page: page, page_size: pageSize }));

export const getSite = (id) => get(`/sites/${encodeURIComponent(id)}`);

export const getSiteAssets = (id, { category = "", page = 1, pageSize = 50 } = {}) =>
  get(`/sites/${encodeURIComponent(id)}/assets`, query({ category: category, page: page, page_size: pageSize }));

export const getAsset = (id) => get(`/assets/${encodeURIComponent(id)}`);

export const getIssues = ({ severity = "", status = "open", code = "", siteId = "", q = "", page = 1, pageSize = 25 } = {}) =>
  get("/issues", query({ severity: severity, status: status, code: code, site_id: siteId, q: q, page: page, page_size: pageSize }));

export const getDataQuality = (operator = "") => get("/data-quality", query({ operator: operator }));
