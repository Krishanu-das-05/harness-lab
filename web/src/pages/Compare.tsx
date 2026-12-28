import { useState } from "react";
import { KnobPills } from "../components/ui";
import { num } from "../format";
import { chooseComparison, configLabel } from "../model";
import type { LabData } from "../model";
import { RunRecord } from "./Run";

export function Compare({ data, params }: { data: LabData; params: URLSearchParams }) {
  const initialTask = params.get("task");
  const initial = data.tasks.some((task) => task.id === initialTask) ? initialTask! :
    data.tasks.find((task) => {
      const pair = chooseComparison(data, task.id);
      return pair.left && pair.right;
    })?.id ?? "T01";
  const defaultPair = chooseComparison(data, initial, params.get("variant") ?? "");
  const [taskId, setTaskId] = useState(initial);
  const [leftId, setLeftId] = useState(defaultPair.left?.run_id ?? "");
  const [rightId, setRightId] = useState(defaultPair.right?.run_id ?? "");
  const baseId = data.report.cells.find((cell) => cell.role === "baseline")?.config_id;
  const runs = data.runs.filter((run) => run.task_id === taskId);
  const leftRuns = runs.filter((run) => run.config_id === baseId);
  const rightRuns = runs.filter((run) => run.config_id !== baseId);
  const left = leftRuns.find((run) => run.run_id === leftId);
  const right = rightRuns.find((run) => run.run_id === rightId);
  return <div className="page comparison-page">
    <div className="page-heading"><p className="eyebrow">Side by side / Baseline vs variant</p>
      <h1>Same task.<br /><em>Two different paths.</em></h1>
      <p className="lede">Inspect the mechanism, not just the final score.
        Both panels are real certified recordings on the same task.</p></div>
    <div className="compare-task-filter"><label>Task<select value={taskId} onChange={(event) => {
      const value = event.target.value;
      const pair = chooseComparison(data, value);
      setTaskId(value); setLeftId(pair.left?.run_id ?? ""); setRightId(pair.right?.run_id ?? "");
    }}>{data.tasks.map((task) => <option key={task.id} value={task.id}>{task.id} / {task.title}</option>)}</select></label>
      <p>Two examples, not an effect estimate. Seeds are independently derived, not paired.
        <a href="#/results"> Use all repeats for the reported comparisons.</a></p></div>
    {left && right && <div className="comparison-deltas" aria-label="Differences between these two recordings only">
      <span className="eyebrow">These two runs only<br />Variant minus baseline</span>
      <div><span>Model steps</span><strong>{right.steps - left.steps > 0 ? "+" : ""}{right.steps - left.steps}</strong></div>
      <div><span>Total tokens</span><strong>{num(right.prompt_tokens + right.completion_tokens - left.prompt_tokens - left.completion_tokens)}</strong></div>
      <div><span>Reference USD</span><strong>{(right.notional_cost_usd - left.notional_cost_usd).toFixed(6)}</strong></div>
      <p>{data.report.complete ? "Descriptive, selected examples." : "Incomplete collection. No comparative conclusion."}</p>
    </div>}
    <div className="comparison-columns">
      <section className="comparison-column"><div className="comparison-column-heading"><span className="eyebrow">A / Control</span><h2>Baseline</h2>
        <label>Recording<select value={leftId} onChange={(event) => setLeftId(event.target.value)}>
          {!leftRuns.length && <option value="">Not collected yet</option>}
          {leftRuns.map((run) => <option key={run.run_id} value={run.run_id}>Repeat {run.repeat_idx + 1} / {run.checker_passed ? "pass" : "fail"} / {run.run_id.slice(0, 8)}</option>)}
        </select></label><KnobPills knobs={left?.knobs} /></div>
        {left ? <RunRecord key={left.run_id} run={left} compact /> : <div className="empty-state"><h3>Baseline pending.</h3><p>There is no certified recording on this task yet.</p></div>}
      </section>
      <section className="comparison-column variant-column"><div className="comparison-column-heading"><span className="eyebrow">B / One knob changed</span>
        <h2>{right ? configLabel(right.config_name) : "Variant"}</h2>
        <label>Configuration &amp; recording<select value={rightId} onChange={(event) => setRightId(event.target.value)}>
          {!rightRuns.length && <option value="">Not collected yet</option>}
          {rightRuns.map((run) => <option key={run.run_id} value={run.run_id}>{configLabel(run.config_name)} / repeat {run.repeat_idx + 1} / {run.checker_passed ? "pass" : "fail"}</option>)}
        </select></label><KnobPills knobs={right?.knobs} highlight={data.report.cells.find((cell) => cell.config_id === right?.config_id)?.knob} /></div>
        {right ? <RunRecord key={right.run_id} run={right} compact /> : <div className="empty-state"><h3>Variant pending.</h3><p>There is no certified variant recording on this task yet.</p></div>}
      </section>
    </div>
  </div>;
}
