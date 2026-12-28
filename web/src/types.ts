export type Knobs = {
  loop: string;
  permissions: string;
  context: string;
  verification: string;
  recovery: string;
};

export type Progress = {
  cells: number;
  runs_total: number;
  runs_done: number;
  requests_per_run: number;
  requests_remaining: number;
  days_remaining: number;
};

export type EvalSummary = { eval_id: string; description: string; repeats: number; progress: Progress };

export type Cell = {
  config: string;
  config_id: string;
  task_id: string;
  role: "baseline" | "variant";
  knob: string | null;
  value: string | null;
  n: number;
  passes: number;
  pass_rate: number | null;
  ci95: [number, number];
  mean_steps: number;
  mean_model_calls: number;
  mean_tokens: number;
  mean_notional_cost_usd: number;
  mean_actual_cost_usd: number;
  token_range: [number, number];
  mean_model_s: number;
  stop_reasons: Record<string, number>;
  failure_types: Record<string, number>;
  retries: number;
  permission_denials: number;
  approvals_requested: number;
  run_ids: string[];
};

export type Comparison = {
  task_id: string;
  knob: string;
  value: string;
  config: string;
  variant: { passes: number; n: number };
  baseline: { passes: number; n: number };
  diff: number;
  ci95: [number, number];
  p_value: number;
  adjusted_p_value: number;
  verdict: "better" | "worse" | "inconclusive";
  delta_mean_tokens: number;
  delta_mean_steps: number;
  delta_mean_notional_cost_usd: number;
};

export type Report = {
  eval_id: string;
  description: string;
  repeats: number;
  generated_at: string;
  model: string;
  provider: string;
  certified_only: boolean;
  progress: Progress;
  cells: Cell[];
  comparisons: Comparison[];
  complete: boolean;
  certified_runs: number;
  execution_digest: string;
  certification_stamp: string;
  conclusion: string;
  failure_types: Record<string, number>;
  statistical_notes: string[];
  notional_pricing: {
    input_per_mtok_usd: number;
    output_per_mtok_usd: number;
    label: string;
  };
};

export type Task = {
  id: string;
  slug: string;
  title: string;
  stresses: string;
  expected_effect: string;
  prompt: string;
  toolset: string[];
  inline: string[];
  fault_profile: Record<string, unknown>;
  approver_rules: Record<string, { tool?: string; path?: string }[]>;
  files: string[];
  demo: boolean;
};

export type Config = {
  name: string;
  config_id: string;
  provider: string;
  model: string;
  knobs: Knobs;
  params: Record<string, unknown>;
};

export type RunSummary = {
  run_id: string;
  eval_id: string | null;
  config_id: string;
  config_name?: string;
  knobs?: Knobs;
  model?: string;
  task_id: string;
  repeat_idx: number;
  mode: string;
  origin: string;
  status: string;
  stop_reason: string | null;
  error_kind: string | null;
  checker_passed: boolean | null;
  final_answer: string | null;
  verifier_verdict: string | null;
  started_at: string;
  git_sha: string;
  model_ms: number;
  model_calls: number;
  tool_calls: number;
  steps: number;
  prompt_tokens: number;
  completion_tokens: number;
  notional_cost_usd: number;
  retries: number;
  faults_injected: number;
  permission_denials: number;
  approvals_requested: number;
  certified_version: string | null;
  superseded: boolean;
  failure_type: string;
};

export type RunDetail = RunSummary & {
  header: Record<string, unknown> | null;
  checker: { passed: boolean; subchecks: Record<string, boolean>; details: Record<string, unknown> } | null;
  final_diff: string;
};

export type ToolCallRef = { id: string; name: string; arguments: string };

export type TimelineItem =
  | {
      seq: number;
      kind: "model_call";
      purpose: string;
      status: string;
      latency_ms: number;
      prompt_tokens: number;
      completion_tokens: number;
      est_prompt_tokens: number;
      content: string | null;
      reasoning?: string | null;
      tool_calls: ToolCallRef[];
      error: string | null;
    }
  | {
      seq: number;
      kind: "tool_call";
      name: string;
      tool_call_id: string;
      args: Record<string, unknown>;
      decision: string;
      decision_reason: string | null;
      decided_by: string;
      status: string;
      result: string;
      duration_ms: number;
    }
  | { seq: number; kind: string; payload: Record<string, unknown> };

export type ModelCallDetail = {
  seq: number;
  purpose: string;
  status: string;
  messages: { role: string; content?: string | null; tool_calls?: unknown[]; tool_call_id?: string }[];
  tools: string[];
};

export type DemoOptions = {
  model: string;
  provider: string;
  tasks: { id: string; title: string; stresses: string }[];
  knobs: Record<keyof Knobs, string[]>;
  remaining_today: number;
  approval_timeout_s: number;
  excluded_tools: string[];
};

export type LiveEvent = {
  i: number;
  run_id?: string;
  seq?: number;
  kind: string;
  payload: Record<string, unknown>;
};

export type AskResponse = {
  answer: string | null;
  error?: string;
  tools_used: string[];
  citations: { run_id: string; task_id: string }[];
};
