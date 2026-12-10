// REST client of Maintenance Management and of the governance actions (see backend/README.md).
// Lists are paged and filtered by the backend. A change names the acting user in the X-KNOT-User header; that
// header identifies who made the change for the audit history. It is not a sign-in and proves nothing.
import { useSyncExternalStore } from "react";
import { API_BASE } from "../api.js";

const USER_KEY = "knot.actingUser";
let acting = null;
try {
  acting = JSON.parse(window.localStorage.getItem(USER_KEY) || "null");
} catch {
  acting = null;
}
const listeners = new Set();
export function setActingUser(user) {
  acting = user || null;
  try {
    if (acting) window.localStorage.setItem(USER_KEY, JSON.stringify(acting));
    else window.localStorage.removeItem(USER_KEY);
  } catch {
    // The choice then lasts for this page only.
  }
  listeners.forEach((fn) => fn());
}
const subscribe = (fn) => {
  listeners.add(fn);
  return () => listeners.delete(fn);
};
export const useActingUser = () => useSyncExternalStore(subscribe, () => acting, () => null);

function query(params) {
  const search = new URLSearchParams();
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== "" && value !== null && value !== undefined) search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : "";
}

const headers = (extra = {}) => (acting ? { ...extra, "X-KNOT-User": String(acting.id) } : extra);

async function read(res) {
  let body = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const err = new Error(body?.message || `Request failed (${res.status})`);
    err.status = res.status;
    err.code = body?.error;
    err.details = Array.isArray(body?.details) ? body.details : [];
    throw err;
  }
  return body;
}

const get = async (path, params) => read(await fetch(`${API_BASE}${path}${query(params)}`, { headers: headers() }));
const post = async (path, body = {}) => read(await fetch(`${API_BASE}${path}`, { method: "POST", headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(body) }));
const upload = async (path, form) => read(await fetch(`${API_BASE}${path}`, { method: "POST", headers: headers(), body: form }));

// Fetches a file and hands it to the browser: opened in a new tab (`open`) or saved under the name the server gives.
async function file(path, params, { open = false, body } = {}) {
  const res = await fetch(`${API_BASE}${path}${query(params)}`, body === undefined ? { headers: headers() }
    : { method: "POST", headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
  if (!res.ok) await read(res);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const name = /filename="?([^";]+)"?/.exec(res.headers.get("Content-Disposition") || "")?.[1];
  const link = document.createElement("a");
  link.href = url;
  if (open) link.target = "_blank";
  else link.download = name || "download";
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  return { name: name || null, reference: res.headers.get("X-Report-Reference") };
}
// A document the backend builds on request (POST) and returns as a file.
const download = (path, body) => file(path, null, { body: body });

const id = encodeURIComponent;
const common = (f) => ({ region: f.region, equipment_type: f.equipmentType, q: f.q, site_id: f.siteId, asset_id: f.assetId, record_type: f.recordType, operator: f.operator });
const paging = (f, sort, order) => ({ sort: f.sort || sort, order: f.order || order, page: f.page || 1, page_size: f.pageSize || 25 });

// ---- reading
export const getUsers = () => get("/api/maintenance/users");
export const getOptions = () => get("/api/maintenance/options");
export const getDashboard = (f = {}) => get("/api/maintenance/dashboard", { ...common(f), date_from: f.dateFrom, date_to: f.dateTo });
export const getPolicies = () => get("/api/maintenance/policies");
export const getSchedules = (f = {}) => get("/api/maintenance/schedules", { ...common(f), state: f.state, due: f.due, date_from: f.dateFrom, date_to: f.dateTo, ...paging(f, "due_date", "asc") });
export const getSchedule = (scheduleId) => get(`/api/maintenance/schedules/${id(scheduleId)}`);
export const getWorkOrders = (f = {}) => get("/api/maintenance/work-orders", { ...common(f), state: f.state, priority: f.priority, technician_id: f.technicianId, unassigned: f.unassigned, date_from: f.dateFrom, date_to: f.dateTo, ...paging(f, "planned_date", "desc") });
export const getWorkOrder = (orderId) => get(`/api/maintenance/work-orders/${id(orderId)}`);
export const getInspections = (f = {}) => get("/api/maintenance/inspections", { ...common(f), state: f.state, technician_id: f.technicianId, has_failures: f.hasFailures, ...paging(f, "completed_at", "desc") });
export const getChecklists = (f = {}) => get("/api/maintenance/checklists", { q: f.q, category: f.category, equipment_type: f.equipmentType, active: f.active });
export const getChecklist = (templateId) => get(`/api/maintenance/checklists/${id(templateId)}`);
export const getDefects = (f = {}) => get("/api/maintenance/defects", { ...common(f), state: f.state, severity: f.severity, escalated: f.escalated, ...paging(f, "id", "desc") });
export const getDefect = (defectId) => get(`/api/maintenance/defects/${id(defectId)}`);
export const getActions = (f = {}) => get("/api/maintenance/corrective-actions", { ...common(f), state: f.state, overdue: f.overdue, technician_id: f.technicianId, ...paging(f, "target_date", "asc") });
export const getApprovals = (f = {}) => get("/api/maintenance/approvals", { ...common(f), decision: f.decision ?? "pending", manager_id: f.managerId, order: f.order || "desc", page: f.page || 1, page_size: f.pageSize || 25 });
export const getTechnicians = (f = {}) => get("/api/maintenance/technicians", { q: f.q, region: f.region, active: f.active });
export const getTechnician = (technicianId) => get(`/api/maintenance/technicians/${id(technicianId)}`);
export const getSiteMaintenance = (siteId) => get(`/api/maintenance/sites/${id(siteId)}/summary`);
export const getAssetMaintenance = (assetId) => get(`/api/maintenance/assets/${id(assetId)}/summary`);
export const getAudit = (f = {}) => get("/api/maintenance/audit", { entity_type: f.entityType, entity_id: f.entityId, page: f.page || 1, page_size: f.pageSize || 25 });
export const getReports = () => get("/api/maintenance/reports");
export const getReport = (kind, region = "") => get(`/api/maintenance/reports/${id(kind)}`, { region: region });
export const downloadReport = (kind, region = "") => file(`/api/maintenance/reports/${id(kind)}/download`, { region: region });
// Site reports: the report of one site as data (preview, Site Maintenance 360) and as a PDF document.
const siteReportChoice = (c = {}) => ({ kind: c.kind || "complete", period: c.period || "all", date_from: c.period === "custom" ? c.dateFrom || null : null, date_to: c.period === "custom" ? c.dateTo || null : null });
export const getSiteReportCatalogue = () => get("/api/maintenance/site-reports");
export const getSiteReport = (siteId, choice) => get(`/api/maintenance/site-reports/${id(siteId)}`, siteReportChoice(choice));
export const downloadSiteReport = (siteId, choice) => download(`/api/maintenance/site-reports/${id(siteId)}/pdf`, siteReportChoice(choice));
export const openEvidence = (fileId) => file(`/api/maintenance/evidence/${id(fileId)}/file`, null, { open: true });

// ---- planning
export const updatePolicy = (policyId, body) => post(`/api/maintenance/policies/${id(policyId)}/update`, body);
export const createSchedule = (body) => post("/api/maintenance/schedules", body);
export const updateSchedule = (scheduleId, body) => post(`/api/maintenance/schedules/${id(scheduleId)}/update`, body);
export const cancelSchedule = (scheduleId, body) => post(`/api/maintenance/schedules/${id(scheduleId)}/cancel`, body);
export const raiseWorkOrder = (scheduleId, body) => post(`/api/maintenance/schedules/${id(scheduleId)}/work-order`, body);
export const generateWorkOrders = (body) => post("/api/maintenance/schedules/generate", body);

// ---- work orders and inspections
export const createWorkOrder = (body) => post("/api/maintenance/work-orders", body);
export const assignWorkOrder = (orderId, body) => post(`/api/maintenance/work-orders/${id(orderId)}/assign`, body);
export const startWorkOrder = (orderId) => post(`/api/maintenance/work-orders/${id(orderId)}/start`);
export const saveInspection = (orderId, body) => post(`/api/maintenance/work-orders/${id(orderId)}/inspection`, body);
export const submitWorkOrder = (orderId) => post(`/api/maintenance/work-orders/${id(orderId)}/submit`);
export const decideWorkOrder = (orderId, body) => post(`/api/maintenance/work-orders/${id(orderId)}/decision`, body);
export const cancelWorkOrder = (orderId, body) => post(`/api/maintenance/work-orders/${id(orderId)}/cancel`, body);

// ---- defects and corrective actions
export const createDefect = (body) => post("/api/maintenance/defects", body);
export const updateDefect = (defectId, body) => post(`/api/maintenance/defects/${id(defectId)}/update`, body);
export const createAction = (body) => post("/api/maintenance/corrective-actions", body);
export const updateAction = (actionId, body) => post(`/api/maintenance/corrective-actions/${id(actionId)}/update`, body);
export const verifyAction = (actionId, body) => post(`/api/maintenance/corrective-actions/${id(actionId)}/verify`, body);

// ---- reference content and people
export const createChecklist = (body) => post("/api/maintenance/checklists", body);
export const updateChecklist = (templateId, body) => post(`/api/maintenance/checklists/${id(templateId)}/update`, body);
export const addChecklistItem = (templateId, body) => post(`/api/maintenance/checklists/${id(templateId)}/items`, body);
export const updateChecklistItem = (itemId, body) => post(`/api/maintenance/checklist-items/${id(itemId)}/update`, body);
export const newChecklistVersion = (templateId, body) => post(`/api/maintenance/checklists/${id(templateId)}/new-version`, body);
export const createTechnician = (body) => post("/api/maintenance/technicians", body);
export const updateTechnician = (technicianId, body) => post(`/api/maintenance/technicians/${id(technicianId)}/update`, body);
export const createUser = (body) => post("/api/maintenance/users", body);

// ---- evidence: a real file, checked by the backend for type and size
export function uploadEvidence({ entityType, entityId, category, file: chosen, note = "" }) {
  const form = new FormData();
  form.append("entity_type", entityType);
  form.append("entity_id", String(entityId));
  form.append("category", category);
  form.append("note", note);
  form.append("file", chosen);
  return upload("/api/maintenance/evidence", form);
}

// ---- governance: duplicate review, issue resolution and audited corrections of an asset record
export const getMatchCandidates = (f = {}) => get("/api/governance/match-candidates", { outcome: f.outcome, reviewed: f.reviewed, q: f.q, page: f.page || 1, page_size: f.pageSize || 25 });
export const reviewMatchCandidate = (candidateId, body) => post(`/api/governance/match-candidates/${id(candidateId)}/review`, body);
export const resolveIssue = (issueId, body) => post(`/api/governance/issues/${id(issueId)}/resolve`, body);
export const correctAsset = (assetId, body) => post(`/api/governance/assets/${id(assetId)}/correct`, body);
export const getAssetHistory = (assetId) => get(`/api/governance/assets/${id(assetId)}/history`);
