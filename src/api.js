// REST client for the local FastAPI backend (see backend/README.md).
export const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/$/, "");

async function parse(res) {
  let body = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const err = new Error(body?.message || `Request failed (${res.status})`);
    err.details = body?.details || [];
    err.status = res.status;
    throw err;
  }
  return body;
}

// Payment data plus network and supporting files. Mapping rules live in the backend configuration.
function uploadForm({ source, support, options = {} }) {
  const form = new FormData();
  source.forEach((f) => form.append("source_file", f));
  support.forEach((f) => form.append("supporting_files", f));
  Object.entries(options).forEach(([k, v]) => form.append(k, String(v)));
  return form;
}

export async function getHealth() {
  return parse(await fetch(`${API_BASE}/api/health`));
}

export async function validateFiles(files) {
  return parse(await fetch(`${API_BASE}/api/validate`, { method: "POST", body: uploadForm(files) }));
}

export async function startProcessing(files, options) {
  return parse(await fetch(`${API_BASE}/api/process`, { method: "POST", body: uploadForm({ ...files, options }) }));
}

export async function getJob(jobId) {
  return parse(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}`));
}

// Search / filter / page through every derived row of a completed job.
export async function getRecords(jobId, { q = "", status = "all", rule = "", page = 1, pageSize = 50 } = {}) {
  const params = new URLSearchParams({ q, status, rule, page: String(page), page_size: String(pageSize) });
  return parse(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/records?${params}`));
}

// Site benchmark of a completed master data run: network sites with the payments mapped to them.
export async function getGis(jobId) {
  return parse(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/gis`));
}

export async function getGisSite(jobId, siteId) {
  return parse(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/gis/sites/${encodeURIComponent(siteId)}`));
}

// Invoice validation: invoice documents (PDF / images) checked against the master database of a completed run
// (jobId) or an uploaded payment file. Starts a background job; poll getJob, then read getInvoiceResults.
export async function validateInvoices({ invoices, paymentFile, jobId }) {
  const form = new FormData();
  invoices.forEach((f) => form.append("invoices", f));
  if (paymentFile) form.append("payment_file", paymentFile);
  else if (jobId) form.append("job_id", jobId);
  return parse(await fetch(`${API_BASE}/api/invoices/validate`, { method: "POST", body: form }));
}

export async function getInvoiceResults(jobId) {
  return parse(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/invoices`));
}

// Data analytics: any data files are profiled (recognised columns, breakdowns, red flags). The loaded data stays
// on the backend under the returned job_id, so further checks can be run on it with runAnalyticsQuery.
export async function analyseData(files) {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  return parse(await fetch(`${API_BASE}/api/analytics`, { method: "POST", body: form }));
}

export async function runAnalyticsQuery(jobId, query) {
  return parse(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/analytics/query`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(query)
  }));
}

export async function downloadOutput(jobId, kind) {
  const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/download/${kind}`);
  if (!res.ok) await parse(res);
  const disposition = res.headers.get("Content-Disposition") || "";
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] || `${kind}.xlsx`;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
