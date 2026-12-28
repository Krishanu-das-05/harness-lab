export const KNOB_ORDER = ["loop", "permissions", "context", "verification", "recovery"] as const;

export const KNOB_LABELS: Record<string, string> = {
  loop: "Loop",
  permissions: "Tool permissions",
  context: "Context",
  verification: "Verification",
  recovery: "Error recovery",
};

export const VALUE_LABELS: Record<string, string> = {
  react: "ReAct",
  plan_execute: "Plan-then-execute",
  single_pass: "Single pass",
  allow_all: "Allow all",
  allowlist: "Allowlist",
  ask_first: "Ask first",
  full: "Full history",
  sliding_window: "Sliding window",
  compaction: "Compaction",
  none: "None",
  verifier: "Verifier",
  retry: "Retry + backoff",
};

export const label = (v: string | null | undefined) => (v ? VALUE_LABELS[v] ?? v : "-");

export function pct(x: number | null | undefined, digits = 0): string {
  return x == null ? "-" : `${(x * 100).toFixed(digits)}%`;
}

export function num(x: number | null | undefined, digits = 0): string {
  if (x == null) return "-";
  return x.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function short(id: string | null | undefined, n = 10): string {
  return id ? id.slice(0, n) : "-";
}

export function secs(ms: number | null | undefined): string {
  return ms == null ? "-" : `${(ms / 1000).toFixed(1)}s`;
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  return d.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

/** Pretty-print a JSON string if it parses; otherwise return it unchanged. */
export function prettyJson(text: string | null | undefined): string {
  if (!text) return "";
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}
