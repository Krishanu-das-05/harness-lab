import { useEffect, useState } from "react";
import { useApi } from "../api";
import { TimelineView } from "../components/Timeline";
import { DiffView, ErrorBox, KnobPills, Loading, PassBadge, StopBadge } from "../components/ui";
import { num, short, when } from "../format";
import { configLabel, OUTCOMES, runLink, SOURCE } from "../model";
import type { LabData } from "../model";
import type { RunDetail, RunSummary, TimelineItem } from "../types";

export function RunRecord({ run, compact = false }: { run: RunSummary; compact?: boolean }) {
  const detail = useApi<RunDetail>(`/api/runs/${run.run_id}`);
  const timeline = useApi<TimelineItem[]>(`/api/runs/${run.run_id}/timeline`);
  const [cursor, setCursor] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const items = timeline.data ?? [];
  const visible = Math.min(cursor ?? items.length, items.length);
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => setCursor((value) => Math.min(items.length, (value ?? 0) + 1)), 1000 / speed);
    return () => window.clearInterval(timer);
  }, [playing, speed, items.length]);
  useEffect(() => {
    if (playing && visible >= items.length) setPlaying(false);
  }, [playing, visible, items.length]);
  if (detail.loading || timeline.loading) return <Loading what="Loading the recording" />;
  if (detail.error || timeline.error) return <ErrorBox error={detail.error || timeline.error || "Recording unavailable."} />;
  if (!detail.data || !Array.isArray(timeline.data) || detail.data.run_id !== run.run_id) {
    return <ErrorBox error="This recording does not match the requested run." />;
  }
  const record = detail.data;
  const checker = record.checker;
  return <div className={`run-record ${compact ? "compact-record" : ""}`}>
    <div className="record-topline"><a className="record-id" href={runLink(run.run_id)}>{short(run.run_id, 12)}</a>
      <span className="badge pass">Replay certified</span><span className="muted small">Repeat {run.repeat_idx + 1}</span></div>
    <div className="run-metrics">
      <div><span>Checker</span><PassBadge passed={run.checker_passed} /></div>
      <div><span>Stop reason</span><StopBadge reason={run.stop_reason} /></div>
      <div><span>Model steps</span><strong>{run.steps}</strong></div>
      <div><span>Total tokens</span><strong>{num(run.prompt_tokens + run.completion_tokens)}</strong></div>
      <div><span>Reference USD</span><strong>${run.notional_cost_usd.toFixed(6)}</strong></div>
    </div>
    <div className="record-checker">
      <div className="section-heading"><h3>Independent checker</h3><span className="small muted">{OUTCOMES[run.failure_type] ?? run.failure_type}</span></div>
      {checker ? <ul className="subchecks">{Object.entries(checker.subchecks).map(([key, passed]) =>
        <li key={key}><span className={passed ? "check-pass" : "check-fail"} aria-label={passed ? "passed" : "failed"}>{passed ? "+" : "x"}</span>
          <code>{key}</code></li>)}</ul> : <p className="muted">No checker detail is available.</p>}
      {record.final_answer && <details><summary>Final answer</summary><pre className="code answer">{record.final_answer}</pre></details>}
    </div>
    <div className="playback">
      <div className="playback-title"><span className="eyebrow">Recorded playback</span><span>{visible} / {items.length} events</span></div>
      <div className="playback-controls">
        <button className="primary" aria-label={playing ? "Pause recording" : "Play recording"} onClick={() => {
          if (!playing && visible >= items.length) setCursor(0);
          setPlaying((value) => !value);
        }}>{playing ? "Pause" : "Play"}</button>
        <button aria-label="Previous event" disabled={visible === 0} onClick={() => { setPlaying(false); setCursor(Math.max(0, visible - 1)); }}>&larr;</button>
        <input type="range" aria-label="Visible timeline events" min={0} max={items.length} value={visible}
          onChange={(event) => { setPlaying(false); setCursor(Number(event.target.value)); }} />
        <button aria-label="Next event" disabled={visible === items.length} onClick={() => { setPlaying(false); setCursor(Math.min(items.length, visible + 1)); }}>&rarr;</button>
        <label className="sr-only" htmlFor={`speed-${run.run_id}`}>Playback speed</label>
        <select id={`speed-${run.run_id}`} value={speed} onChange={(event) => setSpeed(Number(event.target.value))}>
          <option value={0.5}>0.5x</option><option value={1}>1x</option><option value={2}>2x</option>
        </select>
      </div>
      <p>Playback reveals stored events. It does not execute tools or call a model. Certification comes from separate offline re-execution.</p>
    </div>
    <div className="record-timeline"><TimelineView runId={run.run_id} items={items.slice(0, visible)} />
      {visible === 0 && <div className="empty-inline"><p>Press play or step forward to reveal the recording.</p></div>}
    </div>
    <details className="artifact-details"><summary>Final workspace diff</summary><DiffView diff={record.final_diff} /></details>
    <details className="artifact-details"><summary>Provenance &amp; reproduction</summary>
      <dl className="provenance"><dt>Recorded</dt><dd>{when(run.started_at)}</dd>
        <dt>Certification</dt><dd><code>{run.certified_version}</code></dd>
        <dt>Source commit</dt><dd>{/^[a-f0-9]{40}$/.test(record.git_sha) ?
          <a href={`${SOURCE}/commit/${record.git_sha}`}>{record.git_sha}</a> : <code>{record.git_sha || "Unavailable"}</code>}</dd>
        <dt>Task hash</dt><dd><code>{String(record.header?.task_spec_hash ?? "Unavailable")}</code></dd>
        <dt>Execution digest</dt><dd><code>{String(record.header?.execution_digest ?? "Unavailable")}</code></dd>
        <dt>Replay locally</dt><dd><code>uv run harness replay {run.run_id}</code></dd></dl>
      <p className="small muted">Replay needs the local run database. The site holds a read-only JSON export, not that database.</p>
    </details>
  </div>;
}

export function RunPage({ id, data }: { id: string; data: LabData }) {
  const run = data.runs.find((item) => item.run_id === id);
  if (!run) return <div className="page page-error"><h1>That run is not in this snapshot.</h1>
    <p>Only certified final-evaluation recordings are published here.</p><a className="button quiet" href="#/runs">Back to recordings</a></div>;
  const task = data.tasks.find((item) => item.id === run.task_id);
  return <div className="page run-page">
    <div className="breadcrumb"><a href="#/runs">Run explorer</a><span>/</span><span>{run.task_id}</span><span>/</span><code>{short(id)}</code></div>
    <div className="page-heading compact"><p className="eyebrow">{run.task_id} / {configLabel(run.config_name)}</p>
      <h1>{task?.title ?? run.task_id}</h1><p className="lede">{task?.prompt}</p>
      <div className="row"><KnobPills knobs={run.knobs} /><a className="text-link" href={`#/compare?task=${run.task_id}`}>Compare on this task &rarr;</a></div></div>
    <RunRecord key={id} run={run} />
  </div>;
}
