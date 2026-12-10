// Maintenance Management: one page per navigation entry, all sharing the acting user and the links between records.
import React, { useMemo } from "react";
import Approvals from "./Approvals.jsx";
import Checklists from "./Checklists.jsx";
import CorrectiveActions from "./CorrectiveActions.jsx";
import Defects from "./Defects.jsx";
import Inspections from "./Inspections.jsx";
import MaintenanceDashboard from "./MaintenanceDashboard.jsx";
import Reports from "./Reports.jsx";
import Schedules, { Policies } from "./Schedules.jsx";
import Site360 from "./Site360.jsx";
import Technicians from "./Technicians.jsx";
import WorkOrders from "./WorkOrders.jsx";
import { UserBar } from "./mui.jsx";

export const MAINTENANCE_PAGES = ["mdash", "mschedules", "mworkorders", "minspections", "mchecklists", "mdefects", "mactions", "mtechs", "mapprovals", "mreports", "mpolicies", "m360"];

// `state`: { preset: { page, filters }, workOrderId, defectId }; `nav` opens records and filtered lists across pages.
export default function Maintenance({ view, state, setState, nav }) {
  // A preset carries filters and, optionally, `_action`: a form to open on arrival (a quick action of the overview).
  const handed = state.preset?.page === view ? state.preset.filters : null;
  const [preset, action] = useMemo(() => {
    if (!handed) return [null, null];
    const { _action, ...filters } = handed;
    return [filters, _action || null];
  }, [handed]);
  const used = () => setState((s) => ({ ...s, preset: null }));
  const list = { nav, preset, onPresetUsed: used };
  return (
    <div className="mm-stack">
      <UserBar />
      {view === "mdash" && <MaintenanceDashboard nav={nav} />}
      {view === "mschedules" && <Schedules {...list} action={action} />}
      {view === "mworkorders" && <WorkOrders {...list} action={action} orderId={state.workOrderId} onSelect={(id) => setState((s) => ({ ...s, workOrderId: id }))} />}
      {view === "minspections" && <Inspections {...list} />}
      {view === "mchecklists" && <Checklists />}
      {view === "mdefects" && <Defects {...list} defectId={state.defectId} onSelect={(id) => setState((s) => ({ ...s, defectId: id }))} />}
      {view === "mactions" && <CorrectiveActions {...list} />}
      {view === "mtechs" && <Technicians nav={nav} />}
      {view === "mapprovals" && <Approvals {...list} />}
      {view === "mreports" && <Reports {...list} action={action} />}
      {view === "mpolicies" && <Policies />}
      {view === "m360" && <Site360 nav={nav} siteId={state.site360} onSelect={(id) => setState((s) => ({ ...s, site360: id }))} />}
    </div>
  );
}
