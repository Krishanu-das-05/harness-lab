import { useState } from "react";
import { CiBar, heatColor, VerdictBadge } from "../components/ui";
import { KNOB_LABELS, label, num, pct } from "../format";
import { configLabel, orderedConfigs, runsLink } from "../model";
import type { LabData } from "../model";
import type { Cell } from "../types";

type Metric = "success" | "tokens" | "cost" | "steps";

export function cellValue(cell: Cell, metric: Metric): string {
  if (!cell.n) return "Pending";
  if (metric === "success") return `${cell.passes}/${cell.n}`;
  if (metric === "tokens") return num(cell.mean_tokens);
  if (metric === "steps") return num(cell.mean_steps, 1);
  return `$${cell.mean_notional_cost_usd.toFixed(6)}`;
}

export function Results({ data }: { data: LabData }) {
  const { report, tasks } = data;
  const configs = orderedConfigs(data);
  const [metric, setMetric] = useState<Metric>("success");
  const [selected, setSelected] = useState<Cell>(report.cells.find((cell) => cell.n > 0) ?? report.cells[0]);
  return <div className="page">
    <div className="page-heading"><p className="eyebrow">The complete matrix / 90 cells</p>
      <h1>Every cell.<br /><em>Including the awkward ones.</em></h1>
      <p className="lede">Nine configurations, ten tasks, three planned repeats. Select a cell to inspect its evidence.
        Empty cells are missing observations &mdash; not failures.</p></div>
    <div className="section-toolbar"><div className="segmented" aria-label="Matrix metric">
      {([["success", "Success"], ["tokens", "Tokens"], ["steps", "Steps"], ["cost", "Reference cost"]] as const).map(([value, text]) =>
        <button key={value} aria-pressed={metric === value} onClick={() => setMetric(value)}>{text}</button>)}</div>
      <span className="small muted">Certified only <span className="legend-dot" /> {report.certified_runs}/270</span></div>
    {!report.complete && <div className="notice"><strong>Collection in progress.</strong> These are observations, not comparative findings.
      Three certified repeats in every cell are required before conclusions appear.</div>}
    <div className="matrix-scroll" role="region" aria-label="Configuration by task results matrix" tabIndex={0}>
      <table className="matrix"><caption className="sr-only">Observed {metric} by configuration and task; select a cell for uncertainty and recorded runs.</caption>
        <thead><tr><th scope="col">Configuration <span className="muted">/ task &rarr;</span></th>
          {tasks.map((task) => <th scope="col" key={task.id} title={task.title}><span>{task.id}</span><small>{task.stresses}</small></th>)}</tr></thead>
        <tbody>{configs.map((config) => <tr key={config.config_id}>
          <th scope="row"><span>{configLabel(config.name)}</span><small>{config.name === "baseline" ? "Control" :
            KNOB_LABELS[report.cells.find((cell) => cell.config_id === config.config_id)?.knob ?? ""]}</small></th>
          {tasks.map((task) => {
            const cell = report.cells.find((item) => item.config_id === config.config_id && item.task_id === task.id)!;
            return <td key={task.id}><button className={`matrix-cell ${cell.n ? "observed" : "pending"} ${selected === cell ? "selected" : ""}`}
              style={{ backgroundColor: cell.n ? heatColor(metric === "success" ? cell.pass_rate : null) : undefined }}
              onClick={() => setSelected(cell)} aria-pressed={selected === cell}
              aria-label={`${configLabel(config.name)}, ${task.id}: ${cellValue(cell, metric)}, ${cell.n} of 3 certified. Inspect cell.`}>
              <strong>{cellValue(cell, metric)}</strong>{metric !== "success" && cell.n > 0 && <small>mean / run</small>}
              {!cell.n && <span className="pending-mark" aria-hidden="true" />}
            </button></td>;
          })}</tr>)}</tbody></table>
    </div>
    <div className="matrix-legend"><span><i className="legend-swatch" /> Success counts, not a ranking</span>
      <span>Colour never replaces the numbers</span><span>Reference cost: ${report.notional_pricing.input_per_mtok_usd.toFixed(2)}/M input + ${report.notional_pricing.output_per_mtok_usd.toFixed(2)}/M output</span></div>
    <section className="cell-inspector" aria-live="polite" aria-label="Selected matrix cell">
      <div><p className="eyebrow">Selected evidence</p><h2>{selected.task_id} <span className="muted">/</span> {configLabel(selected.config)}</h2>
        <p>{tasks.find((task) => task.id === selected.task_id)?.title}</p>
        <span className="badge">{selected.role === "baseline" ? "Baseline control" : `${KNOB_LABELS[selected.knob ?? ""]}: ${label(selected.value)}`}</span></div>
      <div className="cell-stat"><span className="eyebrow">Checker success</span><strong>{selected.n ? `${selected.passes}/${selected.n}` : "Not run"}</strong>
        {selected.n > 0 ? <><CiBar lo={selected.ci95[0]} hi={selected.ci95[1]} point={selected.pass_rate ?? undefined} />
          <small>Wilson 95% CI {pct(selected.ci95[0])}&ndash;{pct(selected.ci95[1])}</small></> : <small>3 repeats planned</small>}</div>
      <div className="cell-stat"><span className="eyebrow">Mean total tokens</span><strong>{selected.n ? num(selected.mean_tokens) : "-"}</strong>
        <small>{selected.n ? `Range ${num(selected.token_range[0])}-${num(selected.token_range[1])}` : "No observation yet"}</small></div>
      <div className="cell-stat"><span className="eyebrow">Mean reference cost</span><strong className="money">{selected.n ? `$${selected.mean_notional_cost_usd.toFixed(6)}` : "-"}</strong>
        <small>Assumed prices; not actual spend</small></div>
      <a className="button primary" href={runsLink(selected)}>Open recorded runs &rarr;</a>
    </section>
    <section className="section">
      <div className="section-heading"><div><p className="eyebrow">Baseline vs variant</p><h2>How much did it change?</h2></div></div>
      {!report.complete ? <div className="empty-inline"><span className="empty-symbol" aria-hidden="true">[&nbsp;]</span><div>
        <h3>Comparisons are withheld until all 270 runs certify.</h3><p>Finishing the baseline first, cherry-picking a task,
          or treating incomplete repeats as findings would answer a different question.</p></div></div> :
        <><p className="muted">Difference is variant minus baseline. Intervals are unadjusted Newcombe 95%;
          directional verdicts also require two-sided Fisher with Holm correction.</p>
          <div className="table-scroll"><table className="data-table"><thead><tr><th>Variant</th><th>Task</th><th>Success difference</th>
            <th>95% CI</th><th>Holm p</th><th>Token delta</th><th>Ref. USD delta</th><th>Evidence</th></tr></thead>
            <tbody>{report.comparisons.map((comparison) => <tr key={`${comparison.config}/${comparison.task_id}`}>
              <th>{configLabel(comparison.config)}</th><td>{comparison.task_id}</td>
              <td>{comparison.diff > 0 ? "+" : ""}{(comparison.diff * 100).toFixed(0)} pp</td>
              <td>{(comparison.ci95[0] * 100).toFixed(0)} to {(comparison.ci95[1] * 100).toFixed(0)} pp</td>
              <td>{comparison.adjusted_p_value.toFixed(3)}</td><td>{num(comparison.delta_mean_tokens)}</td>
              <td>{comparison.delta_mean_notional_cost_usd.toFixed(6)}</td><td><VerdictBadge verdict={comparison.verdict} /></td>
            </tr>)}</tbody></table></div></>}
    </section>
    <section className="section"><div className="section-heading"><div><p className="eyebrow">The task set</p><h2>What are we asking the agent to do?</h2></div></div>
      <div className="task-catalog">{tasks.map((task) => <details key={task.id}>
        <summary><span className="task-id">{task.id}</span><strong>{task.title}</strong><span className="badge">{task.stresses}</span></summary>
        <div className="task-body"><p>{task.prompt}</p><p className="small"><strong>Available tools:</strong> {task.toolset.join(", ")}</p>
          <p className="small muted"><strong>Design hypothesis, not a finding:</strong> {task.expected_effect}</p></div>
      </details>)}</div></section>
  </div>;
}
