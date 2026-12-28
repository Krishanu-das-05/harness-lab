import type { Cell, Config, Report, RunSummary, Task } from "./types";

export const SOURCE = "https://github.com/Krishanu-das-05/harness-lab";
export const EVAL = "full-v1";
export const RUN_ID = /^[a-f0-9]{32}$/;

export type LabData = { report: Report; runs: RunSummary[]; tasks: Task[]; configs: Config[] };
export type Route = { path: string; params: URLSearchParams };

export function parseRoute(hash: string): Route {
  const raw = hash.replace(/^#/, "") || "/";
  const [path, query = ""] = raw.split("?", 2);
  return { path: path.startsWith("/") && path.length <= 128 ? path : "/not-found",
    params: new URLSearchParams(query.slice(0, 2048)) };
}

const object = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const finite = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value) && value >= 0;

export function validateData(report: unknown, runs: unknown, tasks: unknown, configs: unknown): LabData {
  const invalid = () => { throw new Error("The published dataset has an unsupported format."); };
  if (!object(report) || report.eval_id !== EVAL || typeof report.complete !== "boolean" ||
      !finite(report.certified_runs) || !object(report.progress) ||
      report.progress.runs_total !== 270 || !Array.isArray(report.cells) ||
      report.cells.length !== 90 || !Array.isArray(report.comparisons) ||
      typeof report.execution_digest !== "string" || !/^[a-f0-9]{64}$/.test(report.execution_digest) ||
      !Array.isArray(runs) || !Array.isArray(tasks) || !Array.isArray(configs)) return invalid();
  for (const cell of report.cells) {
    if (!object(cell) || !finite(cell.n) || !Number.isInteger(cell.n) || cell.n > 3 ||
        !finite(cell.passes) || !Number.isInteger(cell.passes) ||
        cell.passes > cell.n || typeof cell.config_id !== "string" ||
        !/^[a-f0-9]{12}$/.test(cell.config_id) || typeof cell.task_id !== "string" ||
        !/^T(?:0[1-9]|10)$/.test(cell.task_id) ||
        !Array.isArray(cell.run_ids) || cell.run_ids.length !== cell.n ||
        !cell.run_ids.every((id: unknown) => typeof id === "string" && RUN_ID.test(id)) ||
        !Array.isArray(cell.ci95) || cell.ci95.length !== 2 ||
        !cell.ci95.every((value: unknown) => finite(value) && value <= 1)) return invalid();
  }
  for (const run of runs) {
    if (!object(run) || typeof run.run_id !== "string" || !RUN_ID.test(run.run_id) ||
        typeof run.task_id !== "string" || !/^T(?:0[1-9]|10)$/.test(run.task_id) ||
        typeof run.config_id !== "string" || !/^[a-f0-9]{12}$/.test(run.config_id) ||
        typeof run.checker_passed !== "boolean" || run.mode !== "record" || run.origin !== "eval" ||
        !finite(run.repeat_idx) || !Number.isInteger(run.repeat_idx) || run.repeat_idx > 2 ||
        !finite(run.steps) ||
        !finite(run.prompt_tokens) || !finite(run.completion_tokens)) return invalid();
  }
  for (const task of tasks) {
    if (!object(task) || typeof task.id !== "string" || typeof task.title !== "string" ||
        typeof task.prompt !== "string" || !Array.isArray(task.toolset)) return invalid();
  }
  for (const config of configs) {
    if (!object(config) || typeof config.name !== "string" || typeof config.config_id !== "string" ||
        !object(config.knobs)) return invalid();
  }
  const data = { report, runs, tasks, configs } as LabData;
  const published = new Set(data.report.cells.flatMap((cell) => cell.run_ids));
  if (new Set(data.report.cells.map((cell) => `${cell.config_id}/${cell.task_id}`)).size !== 90 ||
      new Set(data.report.cells.map((cell) => cell.config_id)).size !== 9 ||
      new Set(data.tasks.map((task) => task.id)).size !== 10 ||
      data.report.cells.some((cell) => !data.configs.some((config) => config.config_id === cell.config_id))) return invalid();
  data.runs = data.runs.filter((run) => published.has(run.run_id) && !run.superseded &&
    run.certified_version === data.report.certification_stamp);
  if (new Set(data.runs.map((run) => run.run_id)).size !== published.size ||
      data.runs.length !== published.size ||
      data.runs.length !== data.report.certified_runs ||
      data.report.cells.some((cell) => cell.run_ids.some((id) => !data.runs.some((run) =>
        run.run_id === id && run.task_id === cell.task_id && run.config_id === cell.config_id))) ||
      data.report.cells.some((cell) => cell.passes !== data.runs.filter((run) =>
        cell.run_ids.includes(run.run_id) && run.checker_passed).length) ||
      (data.report.complete && (data.report.certified_runs !== 270 ||
        data.report.cells.some((cell) => cell.n !== 3)))) return invalid();
  return data;
}

export function orderedConfigs(data: LabData): Config[] {
  const ids = [...new Set(data.report.cells.map((cell) => cell.config_id))];
  return ids.map((id) => data.configs.find((config) => config.config_id === id))
    .filter((config): config is Config => !!config);
}

export function configLabel(name?: string): string {
  const labels: Record<string, string> = {
    baseline: "Baseline", loop_single_pass: "Single pass", loop_plan_execute: "Plan + execute",
    perm_allowlist: "Allowlist", perm_ask_first: "Ask first", ctx_sliding_window: "Sliding window",
    ctx_compaction: "Compaction", verify_verifier: "Verifier", recovery_retry: "Retry + backoff",
  };
  return name ? labels[name] ?? name : "Unknown configuration";
}

export const OUTCOMES: Record<string, string> = {
  success: "Checker success",
  unsafe_side_effect: "Unsafe side effect",
  max_steps: "Step limit",
  max_tokens_budget: "Token budget",
  max_cost_budget: "Cost budget",
  model_error: "Model error",
  injected_model_error: "Injected model error",
  request_too_large: "Provider request-size limit",
  tool_error_fatal: "Fatal tool error",
  checker_failure_with_denial: "Checker failure with a denial",
  checker_failure: "Checker failure",
};

export function runLink(id: string): string {
  return RUN_ID.test(id) ? `#/run/${id}` : "#/runs";
}

export function runsLink(cell: Cell): string {
  return `#/runs?task=${encodeURIComponent(cell.task_id)}&config=${encodeURIComponent(cell.config_id)}`;
}

export function filterRuns(runs: RunSummary[], task: string, config: string, outcome: string) {
  return runs.filter((run) => (!task || run.task_id === task) &&
    (!config || run.config_id === config) &&
    (!outcome || (outcome === "pass" ? run.checker_passed : !run.checker_passed)));
}

export function chooseComparison(data: LabData, task: string, variant = "") {
  const baseId = data.report.cells.find((cell) => cell.role === "baseline")?.config_id;
  const available = data.runs.filter((run) => run.task_id === task);
  const left = available.find((run) => run.config_id === baseId);
  const right = available.find((run) => run.config_id !== baseId &&
    (!variant || run.config_name === variant || run.config_id === variant) &&
    (!left || run.repeat_idx === left.repeat_idx)) ??
    available.find((run) => run.config_id !== baseId &&
      (!variant || run.config_name === variant || run.config_id === variant));
  return { left, right, available };
}
