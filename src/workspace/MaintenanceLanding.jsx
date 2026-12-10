// Preventive Maintenance & Network Operations: the landing page of the maintenance workspace.
// Every figure comes from the inventory and maintenance endpoints. Source inventory figures and demonstration
// records are shown in separate bands, and each insight states the rule and the figure it rests on.
import React from "react";
import {
  AlertOctagon, Boxes, CalendarClock, FileDown, Radar, SlidersHorizontal, CalendarPlus, ClipboardCheck, ClipboardList, FileBarChart2, Gauge, HardHat, ListChecks, MapPinned, Network,
  PackageSearch, Plus, RadioTower, ShieldAlert, Stamp, TriangleAlert, UserPlus, Wrench
} from "lucide-react";
import { getOverview } from "../inventory/inventoryApi.js";
import { LoadState, useLoad, words } from "../inventory/ui.jsx";
import { getAudit, getDashboard, getMatchCandidates, getPolicies, getTechnicians, useActingUser } from "../maintenance/maintenanceApi.js";
import { Disclosure, UserBar, canAct, moment, stateLabel } from "../maintenance/mui.jsx";
import { Alerts, Columns, Distribution, Intelligence, ModuleLink, Ranked, Section, Stat, num } from "./parts.jsx";

const STATE_COLOR = { pending: "#f79009", verified: "#0e9384", planned: "#7fa6ff", completed: "#0e9384", work_order_raised: "#1e49e2", cancelled: "#98a2b3", open: "#b54708", assigned: "#1e49e2", in_progress: "#5925dc", pending_approval: "#f79009", rework: "#b42318", approved: "#0e9384", rejected: "#b42318" };
const SEVERITY_COLOR = { Critical: "#b42318", High: "#f79009", Medium: "#1e49e2", Low: "#98a2b3" };
const byState = (counts) => Object.entries(counts || {}).map(([code, value]) => ({ label: stateLabel(code), code, value, color: STATE_COLOR[code] })).sort((a, b) => b.value - a.value);
const monthLabel = (month) => new Date(`${month}-01T00:00:00`).toLocaleDateString("en-GB", { month: "short", year: "2-digit" });
const monthEnd = (month) => { const [y, m] = month.split("-").map(Number); return `${month}-${String(new Date(y, m, 0).getDate()).padStart(2, "0")}`; };
const share = (part, whole) => (whole ? `${((part / whole) * 100).toFixed(1)}%` : "—");
const ENTITY = { work_order: "Work order", defect: "Defect", corrective_action: "Corrective action", schedule: "Schedule", policy: "Policy", checklist: "Checklist", technician: "Technician", asset: "Equipment record", import_issue: "Import issue", match_candidate: "Duplicate review", evidence: "Evidence" };

const GROUPS = [
  ["Network Inventory", "What the network consists of", [
    ["network", Network, "Network Overview", "Sites, technologies and equipment on the map and in figures"],
    ["sites", RadioTower, "Site Repository", "Find a site; open its location, equipment and maintenance"],
    ["equipment", Boxes, "Equipment Register", "Every equipment record, with its origin and maintenance"],
    ["quality", ShieldAlert, "Data Quality", "Import issues, possible duplicates and source limitations"]]],
  ["Maintenance Planning", "What must be done, and how often", [
    ["mschedules", CalendarClock, "Preventive Maintenance", "The schedule, policies and frequencies"],
    ["mchecklists", ClipboardList, "Checklist Library", "What each inspection covers, by equipment type"],
    ["mpolicies", SlidersHorizontal, "Maintenance Policies and Frequency Matrix", "The policy and frequency of each equipment type"]]],
  ["Maintenance Execution", "The work in the field", [
    ["mworkorders", Wrench, "Work Orders", "Raise, assign and follow work to approval"],
    ["minspections", ClipboardCheck, "Inspections", "Checklist results of every inspection"],
    ["mtechs", HardHat, "Technician Management", "People, expertise and workload"]]],
  ["Maintenance Governance", "Control and evidence", [
    ["mdefects", TriangleAlert, "Defects", "Failed checks with severity, owner and closure"],
    ["mactions", ListChecks, "Corrective Actions", "Progress, completion and verification"],
    ["mapprovals", Stamp, "Approvals", "Submitted work awaiting a manager"],
    ["mreports", FileBarChart2, "Maintenance Reports", "Site reports as PDF, network reports as Excel"],
    ["m360", Radar, "Site Maintenance 360", "The complete maintenance position of one site"]]]
];

export default function MaintenanceLanding({ nav }) {
  const user = useActingUser();
  const inventory = useLoad(() => getOverview(), []);
  const dash = useLoad(() => getDashboard(), []);
  const people = useLoad(() => getTechnicians(), []).data;
  const policies = useLoad(() => getPolicies(), []).data;
  const audit = useLoad(() => getAudit({ pageSize: 8 }), []).data;
  const matches = useLoad(() => getMatchCandidates({ pageSize: 1 }), []).data;
  const inv = inventory.data;
  const d = dash.data;
  const manager = canAct(user, "manager");
  const technician = user?.role === "technician" || user?.role === "administrator";
  const noManufacturer = inv ? inv.assets.total - inv.manufacturers.assets : 0;
  const demoOnly = d && d.composition.work_orders.operational === 0 && d.composition.work_orders.demonstration > 0;

  const actions = [
    manager && { label: "Create Work Order", icon: Plus, primary: true, run: () => nav.go("mworkorders", { _action: "create" }) },
    manager && { label: "Schedule Maintenance", icon: CalendarPlus, run: () => nav.go("mschedules", { _action: "create" }) },
    technician && { label: "Start Inspection", icon: ClipboardCheck, run: () => nav.go("mworkorders", { state: "assigned", ...(user.technician_id ? { technicianId: String(user.technician_id) } : {}) }) },
    manager && { label: "Assign Technician", icon: UserPlus, run: () => nav.go("mworkorders", { unassigned: "true" }) },
    manager && { label: "Review Approvals", icon: Stamp, run: () => nav.go("mapprovals", { decision: "pending" }) },
    { label: "Review Defects", icon: TriangleAlert, run: () => nav.go("mdefects", { state: "open" }) },
    { label: "View Equipment Register", icon: PackageSearch, run: () => nav.page("equipment") },
    { label: "Explore Network Sites", icon: MapPinned, run: () => nav.page("sites") },
    { label: "Site Maintenance 360", icon: Radar, run: () => nav.page("m360") },
    { label: "Site Maintenance PDF", icon: FileDown, run: () => nav.page("mreports") }
  ].filter(Boolean);

  return (
    <>
      <div className="ws-hero is-pm">
        <div>
          <span className="ws-hero-eyebrow">Preventive Maintenance workspace</span>
          <h1>Preventive Maintenance &amp; Network Operations</h1>
          <p>Manage network infrastructure, plan preventive maintenance, monitor equipment health and drive operational compliance.</p>
        </div>
        <div className="ws-hero-actions">
          <button type="button" className="button is-solid" onClick={() => nav.page("mdash")}><Gauge size={14} /> Detailed dashboard</button>
          <button type="button" className="button" onClick={() => nav.page("mreports")}><FileBarChart2 size={14} /> Reports</button>
        </div>
      </div>
      <UserBar />

      <LoadState error={inventory.error || dash.error} loading={inventory.loading || dash.loading}>
        {inv && d && (
          <>
            <div className="ws-band">
              <h3>Network inventory <small>Sites and equipment records held in KNOT.</small></h3>
              <div className="ws-stats">
                <Stat icon={RadioTower} label="Network sites" value={num(inv.sites.total)} sub={`${num(inv.sites.regions)} regions · ${num(inv.sites.with_equipment)} with equipment records`} onClick={() => nav.page("sites")} />
                <Stat icon={Boxes} label="Equipment records" value={num(inv.assets.records)} sub={`${num(inv.assets.verified)} verified on site · ${num(inv.assets.total)} from operator source files`} onClick={() => nav.page("equipment")} />
                <Stat icon={PackageSearch} label="Sites with equipment in the source files" value={num(inv.sites.with_equipment)} sub={`${num(inv.sites.without_equipment)} sites without`} onClick={() => nav.inventory("sites", { hasEquipment: "true" })} />
              </div>
            </div>

            <div className="ws-band">
              <h3>Maintenance <small>Measured against the reference date {d.reference_date}.</small></h3>
              <div className="ws-stats">
                <Stat icon={CalendarClock} label="Scheduled maintenance" value={num(d.schedules.total)} sub={`${num(d.schedules.by_state.planned || 0)} planned`} onClick={() => nav.go("mschedules")} />
                <Stat icon={CalendarClock} label="Upcoming, next 30 days" value={num(d.schedules.upcoming_30_days)} sub={`${num(d.schedules.due_today)} due on the reference date`} onClick={() => nav.go("mschedules", { due: "upcoming" })} />
                <Stat icon={AlertOctagon} label="Overdue maintenance" value={num(d.schedules.overdue)} sub="planned, past the due date" tone={d.schedules.overdue ? "bad" : undefined} onClick={() => nav.go("mschedules", { due: "overdue" })} />
                <Stat icon={Wrench} label="Open work orders" value={num(d.work_orders.open)} sub={`of ${num(d.work_orders.total)} work orders`} onClick={() => nav.go("mworkorders")} />
                <Stat icon={TriangleAlert} label="Open defects" value={num(d.defects.open)} sub={`${num(d.defects.critical_open)} critical`} tone={d.defects.critical_open ? "bad" : undefined} onClick={() => nav.go("mdefects", { state: "open" })} />
                <Stat icon={Stamp} label="Pending approvals" value={num(d.approvals.pending)} sub="submitted, awaiting a manager" tone={d.approvals.pending ? "warn" : undefined} onClick={() => nav.go("mapprovals", { decision: "pending" })} />
                <Stat icon={Gauge} label="Completion rate" value={`${d.schedules.completion_rate}%`} unavailable={d.schedules.completion_rate === null ? "No schedule has fallen due yet" : null}
                  sub={`${num(d.schedules.completed_to_date)} completed of ${num(d.schedules.due_to_date)} due to date`} />
              </div>
              <Disclosure text={d.disclosure} />
            </div>

            <Section title="Operational Attention Required" sub="Counted now from the database. Select an item to open exactly the records it counts.">
              <Alerts empty="Nothing needs attention: no overdue maintenance, critical defect, pending approval or unassigned work order." items={[
                { label: "maintenance schedules overdue", note: `Planned and past due as of ${d.reference_date}`, value: d.schedules.overdue, tone: "bad", icon: AlertOctagon, onOpen: () => nav.go("mschedules", { due: "overdue" }) },
                { label: "critical defects open", note: "Severity Critical, not yet closed", value: d.defects.critical_open, tone: "bad", icon: TriangleAlert, onOpen: () => nav.go("mdefects", { severity: "Critical", state: "open" }) },
                { label: "inspections awaiting manager approval", note: "Submitted for review; no decision recorded", value: d.approvals.pending, tone: "warn", icon: Stamp, onOpen: () => nav.go("mapprovals", { decision: "pending" }) },
                { label: "open work orders with no technician", note: "Assign them so the work can start", value: people?.unassigned_open_work_orders || 0, tone: "warn", icon: UserPlus, onOpen: () => nav.go("mworkorders", { unassigned: "true" }) },
                { label: "corrective actions past their target date", note: "Not completed by the target date", value: d.corrective_actions.overdue, tone: "warn", icon: ListChecks, onOpen: () => nav.go("mactions", { overdue: "true" }) },
                { label: "schedules due on the reference date", note: "Sites and equipment to inspect today", value: d.schedules.due_today, tone: "brand", icon: CalendarClock, onOpen: () => nav.go("mschedules", { due: "due_today" }) },
                { label: "equipment records with no manufacturer", note: "Records from operator source files; the source does not state it", value: noManufacturer, tone: "brand", icon: Boxes, onOpen: () => nav.inventory("equipment", { hasManufacturer: "false" }) },
                { label: "import issues needing a decision", note: "Source rows held or values left out", value: inv.issues.review, tone: "brand", icon: ShieldAlert, onOpen: () => nav.page("quality") }
              ]} />
            </Section>

            <Section title="Quick Actions" sub={user ? `Actions open to ${user.name} (${user.role}).` : "Viewing only. Choose who is acting above to see the actions of that role."}>
              <div className="ws-actions">
                {actions.map((a) => <button key={a.label} type="button" className={`ws-action ${a.primary ? "is-primary" : ""}`} onClick={a.run}><a.icon size={15} /> {a.label}</button>)}
              </div>
            </Section>

            <Intelligence
              method="Findings from fixed rules applied to the figures on this page. Each states what was observed and where; the next step is a suggestion, not a measured outcome."
              empty="No rule is triggered by the current figures."
              insights={insights({ d, inv, people, policies, matches, noManufacturer, demoOnly, nav })} />

            <Section title="Maintenance at a glance" sub="Select a segment or a bar to open the records behind it.">
              <article className="ws-chart ws-chart-wide"><h3>Scheduled and completed maintenance by month</h3>
                <p>Schedules by the month they fall due, {d.monthly.length ? `${monthLabel(d.monthly[0].month)} to ${monthLabel(d.monthly[d.monthly.length - 1].month)}` : "no dated schedule"}. Months after the reference date {d.reference_date} are planned work. Select a month to open its schedules.</p>
                <Columns empty="No schedule carries a due date." format={num}
                  periods={d.monthly.map((m) => ({ label: monthLabel(m.month), month: m.month, completed: m.completed, open: m.scheduled - m.completed }))}
                  series={[{ key: "completed", label: "Completed", color: "#0e9384" }, { key: "open", label: "Scheduled, not completed", color: "#c7b9f0" }]}
                  onSelect={(p) => nav.go("mschedules", { dateFrom: `${p.month}-01`, dateTo: monthEnd(p.month) })} />
              </article>
              <div className="ws-grid">
                <article className="ws-chart"><h3>Maintenance schedules by status</h3><Distribution unit="schedules" rows={byState(d.schedules.by_state)} onSelect={(r) => nav.go("mschedules", { state: r.code })} /></article>
                <article className="ws-chart"><h3>Work orders by status</h3><Distribution unit="work orders" rows={byState(d.work_orders.by_state)} onSelect={(r) => nav.go("mworkorders", { state: r.code })} /></article>
                <article className="ws-chart"><h3>Open defects by severity</h3>
                  <Ranked empty="No defect is open." rows={["Critical", "High", "Medium", "Low"].map((s) => ({ label: s, value: d.defects.open_by_severity[s] || 0, color: SEVERITY_COLOR[s] }))} onSelect={(r) => nav.go("mdefects", { severity: r.label, state: "open" })} /></article>
                <article className="ws-chart"><h3>Maintenance activity by region</h3><p>Work orders; the ten regions with the most.</p>
                  <Ranked empty="No work order is recorded." rows={d.regions.slice().sort((a, b) => b.work_orders - a.work_orders).slice(0, 10).map((r) => ({ label: r.name || "Not stated", value: r.work_orders, note: `${num(r.overdue_schedules)} overdue schedules, ${num(r.open_defects)} open defects`, inert: !r.name }))}
                    onSelect={(r) => nav.go("mworkorders", { region: r.label })} /></article>
                <article className="ws-chart"><h3>Maintenance by equipment type</h3><p>Work orders per equipment type.</p>
                  <Ranked color="#5b2fc9" empty="No work order is recorded." rows={d.equipment_types.slice().sort((a, b) => b.work_orders - a.work_orders).map((t) => {
                    const code = inv.equipment_types.find((x) => x.name === t.name)?.code;
                    return { label: t.name || "Not stated", code, value: t.work_orders, note: `${num(t.overdue_schedules)} overdue schedules, ${num(t.open_defects)} open defects`, inert: !code };
                  })} onSelect={(r) => nav.go("mworkorders", { equipmentType: r.code })} /></article>
                <article className="ws-chart"><h3>Corrective action status</h3><p>{num(d.corrective_actions.overdue)} past their target date.</p>
                  <Distribution unit="actions" rows={byState(d.corrective_actions.by_state)} onSelect={(r) => nav.go("mactions", { state: r.code })} /></article>
                <article className="ws-chart"><h3>Approval pipeline</h3><p>Submitted work by the manager's decision. Pending work is not approved work.</p>
                  <Distribution unit="submissions" rows={byState(d.approvals.by_decision)} onSelect={(r) => nav.go("mapprovals", { decision: r.code })} /></article>
                <article className="ws-chart"><h3>Technician workload</h3><p>Work orders open or awaiting approval; the ten busiest of {num(d.technician_count)}.</p>
                  <Ranked color="#3b2a9a" empty="No work order is assigned." rows={d.technicians.slice(0, 10).map((t) => ({ id: t.id, label: t.name, value: t.open + t.awaiting_approval, note: t.region || "" }))} onSelect={(r) => nav.go("mworkorders", { technicianId: String(r.id) })} /></article>
                <article className="ws-chart"><h3>Equipment by type</h3><p>Records from operator source files.</p>
                  <Ranked empty="No equipment is recorded." rows={inv.equipment_types.filter((t) => t.assets > 0).sort((a, b) => b.assets - a.assets).map((t) => ({ label: t.name, code: t.code, value: t.assets }))} onSelect={(r) => nav.inventory("equipment", { equipmentType: r.code })} /></article>
                <article className="ws-chart"><h3>Sites with equipment records</h3><p>A site without records is not a site without equipment: the source holds none.</p>
                  <Distribution unit="sites" rows={[{ label: "With equipment records", value: inv.sites.with_equipment, color: "#00338d", filter: "true" }, { label: "No equipment records", value: inv.sites.without_equipment, color: "#d0d5dd", filter: "false" }]} onSelect={(r) => nav.inventory("sites", { hasEquipment: r.filter })} /></article>
              </div>
            </Section>

            <Section title="Modules" sub="Everything in this workspace, grouped by what it is for.">
              <div className="ws-groups">
                {GROUPS.map(([title, purpose, modules], i) => (
                  <div key={title} className="ws-group">
                    <h3><em>0{i + 1}</em>{title}</h3><p>{purpose}</p>
                    {modules.map(([id, icon, name, desc]) => <ModuleLink key={id} icon={icon} title={name} desc={desc} onOpen={() => nav.page(id)} />)}
                  </div>
                ))}
              </div>
            </Section>

            <Section title="Recent activity" sub="Changes users have made in the application, from the audit history. Imported records are not activity and are not listed.">
              {!audit ? <p className="ws-empty-line">Loading…</p> : audit.items.length === 0
                ? <p className="ws-empty-line">No change has been made in the application yet. Work orders raised, inspections submitted, defects and approvals will appear here as they happen.</p>
                : (
                  <ul className="ws-activity">
                    {audit.items.map((e) => (
                      <li key={e.id}>
                        <span>
                          <b>{ENTITY[e.entity_type] || words(e.entity_type)}</b> {words(e.action).toLowerCase()} by {e.user || "unknown user"}{e.role ? ` (${e.role})` : ""}
                          {e.entity_type === "work_order" && <> · <button type="button" className="link-button" onClick={() => nav.openWorkOrder(e.entity_id)}>open</button></>}
                          {e.entity_type === "defect" && <> · <button type="button" className="link-button" onClick={() => nav.openDefect(e.entity_id)}>open</button></>}
                        </span>
                        <small>{moment(e.at)}</small>
                      </li>
                    ))}
                  </ul>
                )}
            </Section>
          </>
        )}
      </LoadState>
    </>
  );
}

// The rules. Each returns a finding only when its condition holds on the figures given.
function insights({ d, inv, people, policies, matches, noManufacturer, demoOnly, nav }) {
  const out = [];
  const planned = d.schedules.by_state.planned || 0;
  if (d.schedules.overdue > 0) {
    const worst = d.regions.filter((r) => r.name).sort((a, b) => b.overdue_schedules - a.overdue_schedules)[0];
    out.push({
      priority: d.schedules.overdue >= 0.05 * Math.max(planned, 1) ? "high" : "medium", title: "Overdue maintenance backlog",
      observed: `${num(d.schedules.overdue)} planned schedules are past their due date (${share(d.schedules.overdue, planned)} of planned schedules).${worst?.overdue_schedules ? ` ${worst.name} has the most: ${num(worst.overdue_schedules)}.` : ""}`,
      source: `Maintenance schedules, status planned, due before ${d.reference_date}`,
      action: "Raise and assign work orders for the overdue schedules, starting with the region that has the most.",
      cta: "Open overdue schedules", onOpen: () => nav.go("mschedules", { due: "overdue" })
    });
  }
  if (d.defects.critical_open > 0) {
    out.push({
      priority: "high", title: "Critical defects remain open",
      observed: `${num(d.defects.critical_open)} of ${num(d.defects.open)} open defects are rated Critical; ${num(d.corrective_actions.overdue)} corrective actions are past their target date.`,
      source: "Defect register and corrective action tracker",
      action: "Confirm an owner and a target date for each critical defect, and verify completed corrective actions.",
      cta: "Open critical defects", onOpen: () => nav.go("mdefects", { severity: "Critical", state: "open" })
    });
  }
  const decided = Object.entries(d.approvals.by_decision).filter(([k]) => k !== "pending").reduce((sum, [, v]) => sum + v, 0);
  if (d.approvals.pending > 0 && d.approvals.pending > decided) {
    out.push({
      priority: decided === 0 ? "high" : "medium", title: "Approval queue is larger than the decisions made",
      observed: `${num(d.approvals.pending)} submitted inspections await a manager; ${num(decided)} decisions have been recorded.`,
      source: "Manager approvals by decision",
      action: "Managers review the queue, oldest first. A work order is not approved until a decision is recorded.",
      cta: "Open the approval queue", onOpen: () => nav.go("mapprovals", { decision: "pending" })
    });
  }
  const loads = (people?.items || []).filter((t) => t.is_active).map((t) => ({ name: t.name, load: t.open + t.awaiting_approval + t.rework })).sort((a, b) => b.load - a.load);
  if (loads.length >= 4) {
    const median = loads[Math.floor(loads.length / 2)].load;
    const top = loads[0];
    if (top.load >= 5 && top.load >= 1.5 * Math.max(median, 1)) {
      out.push({
        priority: top.load >= 2 * Math.max(median, 1) ? "medium" : "low", title: "Workload is uneven across technicians",
        observed: `${top.name} holds ${num(top.load)} work orders that are open, in rework or awaiting approval; the median technician holds ${num(median)}. ${num(loads.filter((t) => t.load === 0).length)} active technicians hold none.`,
        source: `Work orders by assigned technician (${num(loads.length)} active technicians)`,
        action: "Reassign open work from the busiest technicians to those with capacity in the same region.",
        cta: "Open technician management", onOpen: () => nav.page("mtechs")
      });
    }
  }
  if (noManufacturer > 0) {
    out.push({
      priority: noManufacturer / inv.assets.total >= 0.25 ? "medium" : "low", title: "Equipment records are missing identifying information",
      observed: `${num(noManufacturer)} of ${num(inv.assets.total)} source-file equipment records (${share(noManufacturer, inv.assets.total)}) have no manufacturer in the source; ${num(inv.assets.verified)} of ${num(inv.assets.records)} equipment records are verified on site.`,
      source: "Network inventory, records from operator source files",
      action: "Collect manufacturer, model and serial number during site visits and record them as audited corrections with their source.",
      cta: "Open these equipment records", onOpen: () => nav.inventory("equipment", { hasManufacturer: "false" })
    });
  }
  const approved = (policies?.items || []).filter((p) => p.state === "approved").length;
  if (policies && policies.items.length > 0 && approved === 0) {
    out.push({
      priority: "medium", title: "No maintenance policy is approved",
      observed: `All ${num(policies.items.length)} maintenance policies are drafts, so no work order is generated automatically for due schedules.`,
      source: "Maintenance policies by status",
      action: "A manager reviews each policy's frequency and approves it; due work orders can then be generated in one step.",
      cta: "Open policies and frequencies", onOpen: () => nav.page("mschedules")
    });
  }
  if (matches?.summary.possible_duplicate > 0) {
    out.push({
      priority: "low", title: "Possible duplicate equipment records await review",
      observed: `${num(matches.summary.possible_duplicate)} record pairs share a site and an equipment type; ${num(matches.reviewed)} of ${num(matches.total)} comparisons have been reviewed by a person.`,
      source: "Duplicate resolution records",
      action: "Review pairs against serial numbers or site verification. Nothing is merged without identifying evidence.",
      cta: "Open duplicate resolution", onOpen: () => nav.page("quality")
    });
  }
  return out;
}
