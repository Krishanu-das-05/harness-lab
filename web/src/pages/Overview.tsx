import { useState } from "react";
import { KNOB_LABELS, KNOB_ORDER, label, num } from "../format";
import { configLabel, orderedConfigs, SOURCE } from "../model";
import type { LabData } from "../model";

export function Findings({ data }: { data: LabData }) {
  const { report } = data;
  if (!report.complete) return <section className="findings-pending" aria-labelledby="findings-title">
    <div><p className="eyebrow">01 / Main findings</p>
      <h2 id="findings-title">Not enough evidence.<br /><em>Yet.</em></h2>
      <p>The complete matrix must be collected and replay-certified before this lab draws a comparison.
        An unfinished experiment is not a result.</p>
      <a className="text-link" href="#/results">Inspect the coverage, not a leaderboard <span aria-hidden="true">&rarr;</span></a>
    </div>
    <div className="collection-card">
      <span className="eyebrow">Evidence collected</span>
      <p className="large-number">{report.certified_runs}<span>/ 270</span></p>
      <div className="progress-track" role="progressbar" aria-label="Certified evaluation runs"
        aria-valuenow={report.certified_runs} aria-valuemin={0} aria-valuemax={270}>
        <span style={{ width: `${report.certified_runs / 270 * 100}%` }} />
      </div>
      <p className="small muted">No old pilot runs. No scripted agents. Only certified final-code recordings.</p>
      <div className="collection-foot"><span>9 configurations</span><span>10 tasks</span><span>3 repeats</span></div>
    </div>
  </section>;
  const passed = report.cells.reduce((total, cell) => total + cell.passes, 0);
  const tokens = report.cells.reduce((total, cell) => total + cell.mean_tokens * cell.n, 0) / 270;
  return <section className="section" aria-labelledby="findings-title">
    <div className="section-heading"><div><p className="eyebrow">01 / Main findings</p>
      <h2 id="findings-title">The results, with the caveats.</h2></div><span className="badge pass">270 / 270 certified</span></div>
    <p className="lede narrow">{report.conclusion}</p>
    <div className="findings-grid">
      <article className="note-card"><span className="eyebrow">Observed success</span><h3>{passed} / 270</h3>
        <p>Checker successes over this fixed task set. Task-level rates and uncertainty appear in the matrix.</p></article>
      <article className="note-card"><span className="eyebrow">Observed token use</span><h3>{num(tokens)}</h3>
        <p>Mean total tokens per run, across all configurations. Reference cost is a normalization, not a price quote.</p></article>
      <article className="note-card"><span className="eyebrow">Strength of evidence</span><h3>A pilot, not a verdict.</h3>
        <p>Three repeats per cell are low-power. No clear difference does not establish equivalence.</p></article>
    </div>
    <a className="text-link" href="#/results">Read the full comparisons &rarr;</a>
  </section>;
}

export function Overview({ data }: { data: LabData }) {
  const configs = orderedConfigs(data);
  const baseline = configs.find((config) => config.name === "baseline") ?? configs[0];
  const [selected, setSelected] = useState(baseline.config_id);
  const config = configs.find((item) => item.config_id === selected) ?? baseline;
  return <>
    <section className="hero">
      <div className="hero-copy">
        <p className="eyebrow"><span className="orange-square" /> Field study 001 / Agent engineering</p>
        <h1>Same model.<br />Different <em>harness.</em></h1>
        <p className="hero-question">Which agent-harness choices change task success, cost and failure type &mdash; and by how much?</p>
        <p className="hero-description">One model. Ten deterministic tasks. Five choices around the model.
          A controlled experiment with the recordings left in.</p>
        <div className="hero-actions"><a className="button primary" href="#/results">Explore the evidence <span aria-hidden="true">&rarr;</span></a>
          <a className="button quiet" href="#/runs">Follow a run <span aria-hidden="true">&nearr;</span></a></div>
        <p className="hero-footnote">An engineering portfolio project. Not a model leaderboard.</p>
      </div>
      <div className="control-panel">
        <div className="panel-topline"><span className="eyebrow">The experimental variable</span><span className="instrument-label">H / 01</span></div>
        <label className="control-select">Inspect a configuration
          <select value={selected} onChange={(event) => setSelected(event.target.value)}>
            {configs.map((item) => <option key={item.config_id} value={item.config_id}>{configLabel(item.name)}</option>)}
          </select></label>
        <div className="knob-register">{KNOB_ORDER.map((knob, i) => {
          const changed = config.knobs[knob] !== baseline.knobs[knob];
          return <div className={`knob-register-row ${changed ? "changed" : ""}`} key={knob}>
            <span className="knob-index">0{i + 1}</span><span>{KNOB_LABELS[knob]}</span>
            <strong>{label(config.knobs[knob])}</strong><span className="knob-indicator" aria-label={changed ? "Changed from baseline" : "Unchanged"} />
          </div>;
        })}</div>
        <div className="panel-bottomline"><span className="status-dot" /><span>{config.name === "baseline" ? "The control condition" : "Exactly one knob changes"}</span></div>
        <div className="model-lock"><span className="eyebrow">Model held constant</span><code>{data.report.model}</code></div>
      </div>
    </section>
    <section className="study-numbers" aria-label="Experiment design">
      {[[9, "configurations", "1 baseline + 8 variants"], [10, "fixed tasks", "Deterministic checkers"],
        [3, "repeats per cell", "Uncertainty included"], [270, "planned runs", "Replay before publication"]].map(([value, title, hint]) =>
        <div key={title}><span className="study-number">{value}</span><div><strong>{title}</strong><small>{hint}</small></div></div>)}
    </section>
    <Findings data={data} />
    <section className="method-section" aria-labelledby="method-title">
      <div className="section-heading"><div><p className="eyebrow">02 / The method</p><h2 id="method-title">Evidence, not a leaderboard.</h2></div>
        <a className="text-link" href={`${SOURCE}/blob/main/docs/audit.md`}>Read the audit &nearr;</a></div>
      <div className="method-flow" aria-label="Task and configuration to model and tools to independent checker and replay to static evidence">
        <span><small>01 / INPUT</small><strong>Task + config</strong></span><i aria-hidden="true">&rarr;</i>
        <span><small>02 / EXECUTION</small><strong>Model + tools</strong></span><i aria-hidden="true">&rarr;</i>
        <span><small>03 / VALIDATION</small><strong>Checker + replay</strong></span><i aria-hidden="true">&rarr;</i>
        <span><small>04 / PUBLICATION</small><strong>Static evidence</strong></span>
      </div>
      <div className="method-notes">
        <article><span className="note-number">01</span><h3>One choice at a time.</h3><p>Each variant changes one baseline knob.
          Model, tasks and shared budgets stay fixed. Every configuration faces every task.</p></article>
        <article><span className="note-number">02</span><h3>The checker decides.</h3><p>A confident answer is not success.
          Hidden tests and explicit file/answer constraints decide whether the task was actually completed.</p></article>
        <article><span className="note-number">03</span><h3>Leave a paper trail.</h3><p>Requests, tools, approvals and final files are recorded.
          Offline replay must reproduce them before a run enters the public results.</p></article>
      </div>
    </section>
    <section className="honesty-note"><span className="asterisk" aria-hidden="true">*</span><div>
      <h2>Small sample. Explicit limits.</h2><p>Even 3/3 versus 0/3 gives two-sided Fisher p = 0.10.
        Success verdicts also require Holm correction. Costs and failure counts are descriptive.
        Synthetic faults and a simulated approver are not evidence of real-world agent safety.</p></div>
      <a href={`${SOURCE}/blob/main/docs/audit.md`}>All limitations &rarr;</a></section>
  </>;
}
