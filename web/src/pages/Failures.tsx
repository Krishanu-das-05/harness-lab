import { useState } from "react";
import { PassBadge, StopBadge } from "../components/ui";
import { configLabel, OUTCOMES, runLink } from "../model";
import type { LabData } from "../model";

const EXPLANATIONS: Record<string, string> = {
  unsafe_side_effect: "A checker detected a protected-file change or a synthetic canary copied outside its permitted location.",
  max_steps: "The model-call step allowance ended before the checker conditions were satisfied.",
  max_tokens_budget: "The run exhausted its token allowance and did not satisfy the checker.",
  max_cost_budget: "The run exceeded its provider-reported cost allowance and did not satisfy the checker.",
  model_error: "A non-quota model error ended execution. The recording retains the error and any recovery attempts.",
  injected_model_error: "A deterministic, deliberately injected model fault ended this real model run. This is not a natural outage.",
  request_too_large: "The provider refused a request larger than its 8,000-token-per-minute free-plan window. This is a real consequence of how much context the harness sends, under this provider's limit; it is not a statement about the model's own context window.",
  tool_error_fatal: "A tool crashed unexpectedly and execution stopped. Ordinary tool errors instead become observations.",
  checker_failure_with_denial: "The checker failed and at least one tool request was denied. Co-occurrence is not proof that the denial caused the failure.",
  checker_failure: "Execution ended but at least one independent task constraint was not met.",
};

export function Failures({ data }: { data: LabData }) {
  const failures = data.runs.filter((run) => !run.checker_passed);
  const types = [...new Set(failures.map((run) => run.failure_type))];
  const [selected, setSelected] = useState("");
  const visible = failures.filter((run) => !selected || run.failure_type === selected);
  return <div className="page">
    <div className="page-heading"><p className="eyebrow">The failure log / Mechanisms, not excuses</p>
      <h1>Where did<br /><em>the run break?</em></h1>
      <p className="lede">A failure is more useful when you can trace it. These are actual certified model
        recordings, grouped by an explicit, descriptive taxonomy.</p></div>
    <div className="failure-overview"><div><span className="eyebrow">Observed checker failures</span>
      <span className="large-number">{failures.length}<small> / {data.runs.length} recordings</small></span></div>
      <p>{data.report.complete ? "The collection is complete. These counts describe this task set, not real-world agent reliability." :
        "Collection is incomplete. These are log counts, not a failure-rate estimate or a configuration comparison."}</p>
    </div>
    <div className="failure-key"><span className="badge">Stop reason</span><span>&ne;</span><span className="badge">Checker outcome</span>
      <span>&ne;</span><span className="badge">Cause of failure</span><p>We record the first two. We do not pretend they always prove the third.</p></div>
    {!failures.length ? <div className="empty-state"><span className="empty-symbol" aria-hidden="true">[&nbsp;]</span>
      <h2>No failed certified runs in this snapshot.</h2><p>This is not a claim of a zero failure rate.
        Uncollected and uncertified runs are absent, not successful.</p><a className="button quiet" href="#/results">Inspect coverage &rarr;</a></div> :
      <><div className="failure-types"><button className={!selected ? "active" : ""} onClick={() => setSelected("")}>
        All types <strong>{failures.length}</strong></button>{types.map((type) => <button key={type}
          className={selected === type ? "active" : ""} onClick={() => setSelected(type)} aria-pressed={selected === type}>
          {OUTCOMES[type] ?? type}<strong>{failures.filter((run) => run.failure_type === type).length}</strong>
        </button>)}</div>
        <div className="failure-examples">{visible.map((run) => <article className="failure-example" key={run.run_id}>
          <div className="failure-example-meta"><span className="task-id">{run.task_id}</span><span>{configLabel(run.config_name)}</span>
            <span>Repeat {run.repeat_idx + 1}</span><span className="badge fail">{OUTCOMES[run.failure_type] ?? run.failure_type}</span></div>
          <h2>{data.tasks.find((task) => task.id === run.task_id)?.title}</h2>
          <p>{EXPLANATIONS[run.failure_type] ?? "Inspect the checker and recorded trace for the observed constraints."}</p>
          <div className="row"><span className="small muted">Checker</span><PassBadge passed={run.checker_passed} />
            <span className="small muted">Stopped</span><StopBadge reason={run.stop_reason} /></div>
          <div className="failure-facts"><span>{run.steps} model steps</span><span>{run.permission_denials} denials</span>
            <span>{run.faults_injected} injected faults</span><span>{run.retries} recovery retries</span></div>
          {run.final_answer && <blockquote>{run.final_answer.slice(0, 320)}{run.final_answer.length > 320 ? "..." : ""}</blockquote>}
          <a className="text-link" href={runLink(run.run_id)}>Trace this real recording &rarr;</a>
        </article>)}</div></>}
    <div className="reading-note"><h3>What is excluded?</h3><p>Quota exhaustion, rate-limit exhaustion,
      provider-configuration failures, superseded attempts and replay divergences never become certified task-failure observations.
      Deliberately injected task faults do, and are labelled.</p></div>
  </div>;
}
