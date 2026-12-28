import type { ReactNode } from "react";
import type { Knobs } from "../types";
import { KNOB_ORDER, label } from "../format";

export function PassBadge({ passed }: { passed: boolean | null | undefined }) {
  if (passed == null) return <span className="badge">n/a</span>;
  return <span className={`badge ${passed ? "pass" : "fail"}`}>{passed ? "pass" : "fail"}</span>;
}

export function VerdictBadge({ verdict }: { verdict: "better" | "worse" | "inconclusive" }) {
  const cls = verdict === "better" ? "pass" : verdict === "worse" ? "fail" : "";
  return <span className={`badge ${cls}`}>{verdict}</span>;
}

const STOP_CLASS: Record<string, string> = {
  final_answer: "pass",
  max_steps: "warn",
  max_tokens_budget: "warn",
  max_cost_budget: "warn",
  model_error: "fail",
  tool_error_fatal: "fail",
};

export function StopBadge({ reason }: { reason: string | null | undefined }) {
  return <span className={`badge ${STOP_CLASS[reason ?? ""] ?? ""}`}>{reason ?? "running"}</span>;
}

export function KnobPills({ knobs, highlight }: { knobs?: Knobs | null; highlight?: string | null }) {
  if (!knobs) return null;
  return (
    <span className="knob-pills">
      {KNOB_ORDER.map((k) => (
        <span key={k} className={`badge ${highlight === k ? "accent" : ""}`} title={k}>
          {label(knobs[k])}
        </span>
      ))}
    </span>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <div className="row muted" role="status">
      <span className="spinner" /> {what}...
    </div>
  );
}

export function ErrorBox({ error }: { error: string }) {
  return (
    <div className="error-box" role="alert">
      {error}
    </div>
  );
}

export function Stat({ label: l, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="card stat">
      <div className="label">{l}</div>
      <div className="value">{value}</div>
      {hint && <div className="muted small">{hint}</div>}
    </div>
  );
}

/** Interval on a fixed axis; `zero` draws the no-difference line for comparisons. */
export function CiBar({ lo, hi, point, min = 0, max = 1, zero }: {
  lo: number; hi: number; point?: number; min?: number; max?: number; zero?: number;
}) {
  const pos = (x: number) => `${((x - min) / (max - min)) * 100}%`;
  return (
    <div className="ci" aria-label={`95% interval ${lo.toFixed(2)} to ${hi.toFixed(2)}`}>
      {zero != null && <div className="zero" style={{ left: pos(zero) }} />}
      <div className="range" style={{ left: pos(lo), width: `calc(${pos(hi)} - ${pos(lo)})` }} />
      {point != null && <div className="point" style={{ left: pos(point) }} />}
    </div>
  );
}

export function DiffView({ diff }: { diff: string }) {
  if (!diff.trim()) return <div className="muted small">No file changes.</div>;
  return (
    <div className="diff">
      {diff.split("\n").map((line, i) => {
        const cls = line.startsWith("+++") || line.startsWith("---") ? "file"
          : line.startsWith("@@") ? "hunk"
          : line.startsWith("+") ? "add"
          : line.startsWith("-") ? "del" : "";
        return <div key={i} className={cls}>{line || " "}</div>;
      })}
    </div>
  );
}

/** Pass-rate colour: red (0) -> amber -> green (1), translucent so text stays readable. */
export function heatColor(rate: number | null): string {
  if (rate == null) return "transparent";
  const hue = Math.round(rate * 130);
  return `hsla(${hue}, 70%, 45%, 0.22)`;
}
