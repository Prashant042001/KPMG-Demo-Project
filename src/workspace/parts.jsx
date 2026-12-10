// Building blocks of the two workspace landing pages: figures, charts, module cards, alerts and the insight panel.
// Charts are plain SVG in the tokens of ../styles.css. Every figure shown is passed in; nothing is computed here
// beyond shares of the values given.
import React from "react";
import { ArrowRight, ArrowUpRight, Lightbulb } from "lucide-react";
import "./workspace.css";

export const PALETTE = ["#00338d", "#1e49e2", "#7fa6ff", "#5925dc", "#0e9384", "#b54708", "#b42318", "#98a2b3"];
export const num = (n, digits = 0) => (typeof n === "number" && Number.isFinite(n) ? n.toLocaleString(undefined, { maximumFractionDigits: digits }) : "—");
// 1,234,567 -> "1.23M": for money totals on a card, with the full value in the tooltip.
export const compact = (n) => (typeof n !== "number" || !Number.isFinite(n) ? "—"
  : Math.abs(n) >= 1e9 ? `${(n / 1e9).toFixed(2)}B` : Math.abs(n) >= 1e6 ? `${(n / 1e6).toFixed(2)}M` : Math.abs(n) >= 1e4 ? `${(n / 1e3).toFixed(1)}K` : num(n, 0));

export function Section({ title, sub, action, children, className = "" }) {
  return (
    <section className={`ws-section ${className}`}>
      <div className="ws-section-head">
        <div><h2>{title}</h2>{sub && <p>{sub}</p>}</div>
        {action}
      </div>
      {children}
    </section>
  );
}

// One figure. `tag` names what the figure counts (for example "Source inventory" or "Demonstration records");
// `unavailable` replaces the value with a short reason instead of a number.
export function Stat({ icon: Icon, label, value, sub, tone, tag, tagTone = "neutral", unavailable, title, onClick }) {
  const body = (
    <>
      <span className="ws-stat-top">{Icon && <i className="ws-stat-icon"><Icon size={15} /></i>}<span>{label}</span>{onClick && <ArrowUpRight size={13} className="ws-stat-go" />}</span>
      {unavailable ? <em className="ws-stat-na">Not available</em> : <strong title={title}>{value}</strong>}
      <small>{unavailable || sub}</small>
      {tag && <span className={`ws-tag is-${tagTone}`}>{tag}</span>}
    </>
  );
  const cls = `ws-stat ${tone ? `is-${tone}` : ""} ${unavailable ? "is-na" : ""}`;
  return onClick ? <button type="button" className={`${cls} is-link`} onClick={onClick}>{body}</button> : <div className={cls}>{body}</div>;
}

// Shares of a whole. With a single category there is nothing to compare, so it is stated in words instead of drawn.
export function Distribution({ rows, unit, onSelect, empty = "No records" }) {
  const shown = rows.filter((r) => r.value > 0);
  const total = shown.reduce((sum, r) => sum + r.value, 0);
  if (total === 0) return <p className="ws-empty-line">{empty}</p>;
  if (shown.length === 1) {
    const only = shown[0];
    return (
      <div className="ws-single">
        <strong>{num(only.value)}</strong>
        <span>All {unit} are <b>{only.label}</b>.</span>
        {onSelect && <button type="button" className="link-button" onClick={() => onSelect(only)}>Open them <ArrowRight size={12} /></button>}
      </div>
    );
  }
  const r = 42;
  const round = 2 * Math.PI * r;
  let offset = 0;
  return (
    <div className="ws-donut">
      <svg viewBox="0 0 120 120" role="img" aria-label={`${unit} by category`}>
        <circle cx="60" cy="60" r={r} fill="none" stroke="var(--line-soft)" strokeWidth="16" />
        {shown.map((row, i) => {
          const length = (row.value / total) * round;
          const arc = (
            <circle key={row.label} cx="60" cy="60" r={r} fill="none" stroke={row.color || PALETTE[i % PALETTE.length]} strokeWidth="16"
              strokeDasharray={`${Math.max(length - 1, 0.5)} ${round}`} strokeDashoffset={-offset} transform="rotate(-90 60 60)">
              <title>{`${row.label}: ${num(row.value)} (${((row.value / total) * 100).toFixed(1)}%)`}</title>
            </circle>
          );
          offset += length;
          return arc;
        })}
        <text x="60" y="58" textAnchor="middle" className="ws-donut-total">{compact(total)}</text>
        <text x="60" y="72" textAnchor="middle" className="ws-donut-unit">{unit}</text>
      </svg>
      <ul className="ws-legend">
        {shown.map((row, i) => (
          <li key={row.label}>
            <i style={{ background: row.color || PALETTE[i % PALETTE.length] }} />
            {onSelect ? <button type="button" className="link-button" onClick={() => onSelect(row)}>{row.label}</button> : <span>{row.label}</span>}
            <b>{num(row.value)}</b><small>{((row.value / total) * 100).toFixed(1)}%</small>
          </li>
        ))}
      </ul>
    </div>
  );
}

// Ranked horizontal bars with the value on each bar; a row with `onSelect` opens the records behind it.
export function Ranked({ rows, onSelect, format = num, empty = "No records", color }) {
  const shown = rows.filter((r) => r.value > 0);
  if (shown.length === 0) return <p className="ws-empty-line">{empty}</p>;
  const max = Math.max(...shown.map((r) => r.value));
  return (
    <ul className="ws-ranked">
      {shown.map((row) => (
        <li key={row.label} title={`${row.label}: ${format(row.value)}${row.note ? ` · ${row.note}` : ""}`}>
          {onSelect && !row.inert ? <button type="button" className="ws-ranked-label link-button" onClick={() => onSelect(row)}>{row.label}</button> : <span className="ws-ranked-label">{row.label}</span>}
          <span className="ws-ranked-track"><i style={{ width: `${(row.value / max) * 100}%`, background: row.color || color || "var(--brand)" }} /></span>
          <b>{format(row.value)}</b>
        </li>
      ))}
    </ul>
  );
}

// Stacked columns: one column per period, one colour per series. Values are labelled in the tooltip and the legend.
export function Columns({ periods, series, format = compact, empty = "No dated payments fall in this period.", onSelect }) {
  const totals = periods.map((p) => series.reduce((sum, s) => sum + (p[s.key] || 0), 0));
  const max = Math.max(...totals, 0);
  if (max === 0) return <p className="ws-empty-line">{empty}</p>;
  const width = 60;
  const height = 150;
  return (
    <div className="ws-columns">
      <svg viewBox={`0 0 ${periods.length * width} ${height + 36}`} role="img" aria-label="Totals per period">
        {[0.25, 0.5, 0.75, 1].map((f) => <line key={f} x1="0" x2={periods.length * width} y1={height - f * height + 12} y2={height - f * height + 12} stroke="var(--line-soft)" />)}
        {periods.map((p, i) => {
          let y = height + 12;
          return (
            <g key={p.label} className={onSelect ? "is-link" : undefined} onClick={onSelect ? () => onSelect(p) : undefined}>
              {series.map((s) => {
                const h = ((p[s.key] || 0) / max) * height;
                y -= h;
                return h > 0 ? <rect key={s.key} x={i * width + 14} y={y} width={width - 28} height={h} fill={s.color} rx="2"><title>{`${p.label} · ${s.label}: ${num(p[s.key], 2)}`}</title></rect> : null;
              })}
              <text x={i * width + width / 2} y={y - 4} textAnchor="middle" className="ws-col-value">{totals[i] ? format(totals[i]) : ""}</text>
              <text x={i * width + width / 2} y={height + 28} textAnchor="middle" className="ws-col-label">{p.label}</text>
            </g>
          );
        })}
      </svg>
      <ul className="ws-legend is-inline">
        {series.map((s) => <li key={s.key}><i style={{ background: s.color }} /><span>{s.label}</span><b>{format(periods.reduce((sum, p) => sum + (p[s.key] || 0), 0))}</b></li>)}
      </ul>
    </div>
  );
}

// A module of the workspace: what it is for, what can be done there, and the button that opens it.
export function ModuleCard({ icon: Icon, title, desc, points = [], cta, onOpen, badge, accent }) {
  return (
    <article className={`ws-module ${accent ? `is-${accent}` : ""}`}>
      <header><span className="ws-module-icon"><Icon size={17} /></span><h3>{title}</h3>{badge}</header>
      <p>{desc}</p>
      {points.length > 0 && <ul>{points.map((p) => <li key={p}>{p}</li>)}</ul>}
      <button type="button" className="button button-outline button-sm" onClick={onOpen}>{cta} <ArrowRight size={13} /></button>
    </article>
  );
}

// A compact entry of a module group: name, one line, opens the module.
export function ModuleLink({ icon: Icon, title, desc, onOpen }) {
  return (
    <button type="button" className="ws-modlink" onClick={onOpen}>
      <span className="ws-module-icon"><Icon size={15} /></span>
      <span><b>{title}</b><small>{desc}</small></span>
      <ArrowRight size={14} />
    </button>
  );
}

const PRIORITY = { high: ["bad", "High priority"], medium: ["warn", "Medium priority"], low: ["neutral", "Low priority"] };

// KNOT Operations Intelligence: findings produced by fixed rules over the figures already on the page.
// Each one separates what was observed (with its source) from what is suggested, and links to the records.
export function Intelligence({ insights, method, empty }) {
  const order = { high: 0, medium: 1, low: 2 };
  const sorted = [...insights].sort((a, b) => order[a.priority] - order[b.priority]);
  return (
    <section className="ws-intel" aria-label="KNOT Operations Intelligence">
      <div className="ws-intel-head">
        <span className="ws-intel-mark"><Lightbulb size={16} /></span>
        <div><h2>KNOT Operations Intelligence</h2><p>{method}</p></div>
        {sorted.length > 0 && <span className="ws-intel-count">{sorted.length} {sorted.length === 1 ? "finding" : "findings"}</span>}
      </div>
      {sorted.length === 0 ? <p className="ws-intel-empty">{empty}</p> : (
        <ol className="ws-insights">
          {sorted.map((x) => (
            <li key={x.title} className={`is-${x.priority}`}>
              <div className="ws-insight-top"><span className={`badge is-${PRIORITY[x.priority][0]}`}>{PRIORITY[x.priority][1]}</span>{x.tag && <span className="ws-tag is-warn">{x.tag}</span>}</div>
              <h3>{x.title}</h3>
              <dl>
                <div><dt>Observed</dt><dd>{x.observed}</dd></div>
                <div><dt>Source</dt><dd>{x.source}</dd></div>
                <div><dt>Suggested next step</dt><dd>{x.action}</dd></div>
              </dl>
              {x.onOpen && <button type="button" className="link-button" onClick={x.onOpen}>{x.cta} <ArrowRight size={12} /></button>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

// Items that need someone's attention, each opening the filtered list it counts.
export function Alerts({ items, empty }) {
  const shown = items.filter((a) => a.value > 0);
  if (shown.length === 0) return <p className="ws-empty-line">{empty}</p>;
  return (
    <ul className="ws-alerts">
      {shown.map((a) => (
        <li key={a.label}>
          <button type="button" className={`ws-alert is-${a.tone}`} onClick={a.onOpen}>
            <span className="ws-alert-icon"><a.icon size={15} /></span>
            <span className="ws-alert-text"><b>{num(a.value)}</b> {a.label}<small>{a.note}</small></span>
            <ArrowRight size={14} />
          </button>
        </li>
      ))}
    </ul>
  );
}
