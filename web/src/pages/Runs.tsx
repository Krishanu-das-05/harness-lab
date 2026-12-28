import { useState } from "react";
import { KnobPills, PassBadge, StopBadge } from "../components/ui";
import { num, short, when } from "../format";
import { configLabel, filterRuns, orderedConfigs, runLink } from "../model";
import type { LabData } from "../model";

export function Runs({ data, params }: { data: LabData; params: URLSearchParams }) {
  const [task, setTask] = useState(params.get("task") ?? "");
  const [config, setConfig] = useState(params.get("config") ?? "");
  const [outcome, setOutcome] = useState("");
  const [focused, setFocused] = useState<string | null>(null);
  const filtered = filterRuns(data.runs, task, config, outcome)
    .sort((left, right) => right.started_at.localeCompare(left.started_at));
  const current = data.runs.find((run) => run.run_id === focused);
  return <div className="page">
    <div className="page-heading"><p className="eyebrow">The paper trail / Certified recordings</p>
      <h1>Don&rsquo;t take<br /><em>the answer on trust.</em></h1>
      <p className="lede">Open a run. Read exactly what the model saw, what tools it requested,
        what the harness allowed, and what the independent checker found.</p></div>
    <div className="filters">
      <label>Task<select value={task} onChange={(event) => setTask(event.target.value)}><option value="">All tasks</option>
        {data.tasks.map((item) => <option key={item.id} value={item.id}>{item.id} / {item.title}</option>)}</select></label>
      <label>Configuration<select value={config} onChange={(event) => setConfig(event.target.value)}><option value="">All configurations</option>
        {orderedConfigs(data).map((item) => <option key={item.config_id} value={item.config_id}>{configLabel(item.name)}</option>)}</select></label>
      <label>Checker outcome<select value={outcome} onChange={(event) => setOutcome(event.target.value)}>
        <option value="">Any outcome</option><option value="pass">Pass</option><option value="fail">Fail</option></select></label>
      <span className="filter-count">{filtered.length} recording{filtered.length === 1 ? "" : "s"}</span>
    </div>
    {!data.report.complete && <p className="notice">This is an incomplete experiment. Individual recordings are inspectable;
      they do not establish which configuration is better.</p>}
    {!filtered.length ? <div className="empty-state"><span className="empty-symbol" aria-hidden="true">[&nbsp;]</span>
      <h2>No certified recordings match.</h2><p>These cells may not have been collected yet.
        Empty is not the same as failed.</p><a className="button quiet" href="#/results">See collection coverage &rarr;</a></div> :
      <div className="table-scroll"><table className="data-table runs-table">
        <thead><tr><th>Run / task</th><th>Configuration</th><th>Checker</th><th>Stop reason</th><th>Steps</th>
          <th>Tokens</th><th>Ref. USD</th><th><span className="sr-only">Inspect recording</span></th></tr></thead>
        <tbody>{filtered.map((run) => <tr key={run.run_id} onMouseEnter={() => setFocused(run.run_id)} onFocus={() => setFocused(run.run_id)}>
          <th><a className="run-name" href={runLink(run.run_id)}><span className="task-id">{run.task_id}</span>{short(run.run_id, 8)}</a>
            <small>Repeat {run.repeat_idx + 1} &middot; {when(run.started_at)}</small></th>
          <td>{configLabel(run.config_name)}</td><td><PassBadge passed={run.checker_passed} /></td><td><StopBadge reason={run.stop_reason} /></td>
          <td className="numeric">{run.steps}</td><td className="numeric">{num(run.prompt_tokens + run.completion_tokens)}</td>
          <td className="numeric">${run.notional_cost_usd.toFixed(6)}</td>
          <td><a className="row-link" aria-label={`Inspect ${run.task_id} ${configLabel(run.config_name)} repeat ${run.repeat_idx + 1}`} href={runLink(run.run_id)}>Inspect &nearr;</a></td>
        </tr>)}</tbody>
      </table></div>}
    {current && <div className="run-hover-note" aria-label="Focused configuration"><strong>{configLabel(current.config_name)}</strong><KnobPills knobs={current.knobs} /></div>}
    <div className="reading-note"><h3>Two facts, not one.</h3><p><strong>Checker</strong> means the task constraints passed or failed.
      <strong> Stop reason</strong> means why execution ended. A final answer can be wrong; a step-limited run can still leave correct files.</p></div>
  </div>;
}
