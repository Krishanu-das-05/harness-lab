import { useState } from "react";
import { getJson } from "../api";
import { prettyJson, secs } from "../format";
import type { ModelCallDetail, TimelineItem } from "../types";
import { StopBadge } from "./ui";

const DECISION_CLASS: Record<string, string> = {
  allow: "pass",
  ask_approved: "pass",
  deny: "fail",
  ask_denied: "fail",
  not_executed: "warn",
};

function Messages({ runId, seq }: { runId: string; seq: number }) {
  const [detail, setDetail] = useState<ModelCallDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  return (
    <details
      onToggle={(e) => {
        if ((e.target as HTMLDetailsElement).open && !detail) {
          getJson<ModelCallDetail>(`/api/runs/${runId}/calls/${seq}`).then(setDetail, (x) => setError(x.message));
        }
      }}
    >
      <summary>What the model saw (request messages)</summary>
      {error && <div className="error-box">{error}</div>}
      {detail && (
        <div className="grid" style={{ marginTop: 8 }}>
          <div className="muted small">Tools offered: {detail.tools.join(", ") || "none"}</div>
          {detail.messages.map((m, i) => (
            <div key={i}>
              <span className="badge">{m.role}</span>
              {m.content && <pre className="code" style={{ marginTop: 4 }}>{m.content}</pre>}
              {m.tool_calls && <pre className="code" style={{ marginTop: 4 }}>{JSON.stringify(m.tool_calls, null, 2)}</pre>}
            </div>
          ))}
        </div>
      )}
    </details>
  );
}

const EVENT_TEXT: Record<string, (p: Record<string, unknown>) => string> = {
  run_started: (p) => `Run started: ${p.config_name} on ${p.task_id} (seed ${p.seed})`,
  checker: (p) => `Checker: ${p.passed ? "PASS" : "FAIL"} ${JSON.stringify(p.subchecks)}`,
  run_finished: (p) => `Finished: ${p.stop_reason}${p.error_kind ? ` (${p.error_kind})` : ""}`,
  plan: (p) => `Plan (${(p.steps as string[]).length} steps${p.parsed ? "" : ", unparsed"}): ${(p.steps as string[]).join(" | ")}`,
  plan_step: (p) => (p.final ? "Final step: call finish" : `Executing plan step ${p.index}`),
  plan_step_cap: (p) => `Plan step ${p.index} ran out of turns`,
  context_window: (p) => `Sliding window dropped ${p.dropped_messages} messages (~${p.est_tokens} tokens sent)`,
  compaction: (p) => `Compacted ${p.compacted_messages} messages: ~${p.est_tokens_before} -> ~${p.est_tokens_after} tokens`,
  verdict: (p) => `Verifier: ${String(p.kind).toUpperCase()}${p.feedback ? ` - ${String(p.feedback).slice(0, 300)}` : ""}`,
  retry: (p) => `Retry ${p.attempt} of ${p.what} after ${p.error} (wait ${p.wait_s}s)`,
  infra_retry: (p) => `Provider rate limit; waited ${p.wait_s}s`,
  fault_injected: (p) => `Injected fault: ${p.error}`,
  malformed_tool_call: (p) => `Malformed tool call ${p.tool}: ${p.error}`,
  divergence: () => "Replay divergence",
};

export function eventText(kind: string, payload: Record<string, unknown>): string {
  const f = EVENT_TEXT[kind];
  return f ? f(payload) : `${kind} ${JSON.stringify(payload)}`;
}

export function TimelineView({ items, runId }: { items: TimelineItem[]; runId?: string }) {
  return (
    <div className="timeline">
      {items.map((item) => {
        if (item.kind === "model_call" && "purpose" in item) {
          return (
            <div key={item.seq} className="step model">
              <div className="step-head">
                <span className="seq">#{item.seq}</span>
                <strong>Model</strong>
                <span className="badge accent">{item.purpose}</span>
                {item.status !== "ok" && <span className="badge fail">{item.status}</span>}
                <span className="muted small" style={{ marginLeft: "auto" }}>
                  {item.prompt_tokens || item.est_prompt_tokens}+{item.completion_tokens} tok - {secs(item.latency_ms)}
                </span>
              </div>
              <div className="step-body">
                {item.error && <div className="error-box">{item.error}</div>}
                {item.content && <pre>{item.content}</pre>}
                {item.tool_calls.map((tc) => (
                  <div key={tc.id} className="small">
                    calls <code>{tc.name}</code>
                    <pre className="code" style={{ marginTop: 4 }}>{prettyJson(tc.arguments)}</pre>
                  </div>
                ))}
                {runId && <Messages runId={runId} seq={item.seq} />}
              </div>
            </div>
          );
        }
        if (item.kind === "tool_call" && "name" in item) {
          return (
            <div key={item.seq} className={`step tool ${item.status}`}>
              <div className="step-head">
                <span className="seq">#{item.seq}</span>
                <strong>Tool</strong>
                <code>{item.name}</code>
                <span className={`badge ${DECISION_CLASS[item.decision] ?? ""}`} title={item.decision_reason ?? ""}>
                  {item.decision}{item.decided_by && item.decided_by !== "policy" ? ` (${item.decided_by})` : ""}
                </span>
                <span className={`badge ${item.status === "ok" ? "pass" : "fail"}`}>{item.status}</span>
                <span className="muted small" style={{ marginLeft: "auto" }}>{item.duration_ms} ms</span>
              </div>
              <div className="step-body">
                <pre className="code">{JSON.stringify(item.args, null, 2)}</pre>
                {item.decision_reason && <div className="muted small">Reason: {item.decision_reason}</div>}
                <details open={item.result.length < 400}>
                  <summary>Result ({item.result.length} chars)</summary>
                  <pre className="code" style={{ marginTop: 6 }}>{item.result}</pre>
                </details>
              </div>
            </div>
          );
        }
        const payload = "payload" in item ? item.payload : {};
        return (
          <div key={item.seq} className="step event">
            <div className="step-head">
              <span className="seq">#{item.seq}</span>
              {item.kind === "run_finished" ? <StopBadge reason={String(payload.stop_reason)} /> : <span className="badge warn">{item.kind}</span>}
              <span className="small">{eventText(item.kind, payload)}</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
