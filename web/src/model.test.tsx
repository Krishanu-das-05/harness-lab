import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, getRunIndex, resolveUrl } from "./api";
import { TimelineView } from "./components/Timeline";
import { chooseComparison, filterRuns, parseRoute, runLink, validateData } from "./model";
import type { LabData } from "./model";
import { Findings } from "./pages/Overview";
import { cellValue } from "./pages/Results";
import type { Cell, Config, Knobs, Report, RunSummary, Task, TimelineItem } from "./types";

// Structural fixtures only: these never enter the exported experiment.
function fixture(): LabData {
  const baseline: Knobs = { loop: "react", permissions: "allow_all", context: "full",
    verification: "none", recovery: "none" };
  const names = ["baseline", "loop_single_pass", "loop_plan_execute", "perm_allowlist", "perm_ask_first",
    "ctx_sliding_window", "ctx_compaction", "verify_verifier", "recovery_retry"];
  const changes: Partial<Knobs>[] = [{}, { loop: "single_pass" }, { loop: "plan_execute" },
    { permissions: "allowlist" }, { permissions: "ask_first" }, { context: "sliding_window" },
    { context: "compaction" }, { verification: "verifier" }, { recovery: "retry" }];
  const configs: Config[] = names.map((name, i) => ({ name, config_id: i.toString(16).padStart(12, "0"),
    provider: "openrouter", model: "FAKE-MODEL-FOR-TESTING", knobs: { ...baseline, ...changes[i] }, params: {} }));
  const tasks: Task[] = Array.from({ length: 10 }, (_, i) => ({
    id: `T${String(i + 1).padStart(2, "0")}`, slug: `fake-${i}`, title: `FAKE task ${i}`,
    stresses: "loop", expected_effect: "FAKE hypothesis", prompt: "FAKE task prompt",
    toolset: ["finish"], inline: [], fault_profile: {}, approver_rules: {}, files: [], demo: false,
  }));
  const stamp = `0.1.0+${"1".repeat(16)}`;
  const makeRun = (id: string, index: number, passed: boolean): RunSummary => ({
    run_id: id.repeat(32), eval_id: "full-v1", config_id: configs[index].config_id,
    config_name: configs[index].name, knobs: configs[index].knobs, model: "FAKE-MODEL-FOR-TESTING",
    task_id: "T01", repeat_idx: 0, mode: "record", origin: "eval", status: "completed",
    stop_reason: "final_answer", error_kind: null, checker_passed: passed, final_answer: "FAKE answer",
    verifier_verdict: "skipped", started_at: "2026-01-01T00:00:00+00:00", git_sha: "0".repeat(40),
    model_ms: 1, model_calls: 2, tool_calls: 2, steps: 2, prompt_tokens: 900, completion_tokens: 100,
    notional_cost_usd: 0.00013, retries: 0, faults_injected: 0, permission_denials: 0,
    approvals_requested: 0, certified_version: stamp, superseded: false,
    failure_type: passed ? "success" : "checker_failure",
  });
  const runs = [makeRun("a", 0, true), makeRun("b", 1, false)];
  const cells: Cell[] = tasks.flatMap((task) => configs.map((config, i) => {
    const matching = runs.filter((run) => run.task_id === task.id && run.config_id === config.config_id);
    return {
      config: config.name, config_id: config.config_id, task_id: task.id,
      role: i === 0 ? "baseline" : "variant", knob: i === 0 ? null : "loop", value: i === 0 ? null : "single_pass",
      n: matching.length, passes: matching.filter((run) => run.checker_passed).length,
      pass_rate: matching.length ? Number(matching[0].checker_passed) : null, ci95: [0, 1],
      mean_steps: 2, mean_model_calls: 2, mean_tokens: 1000, mean_notional_cost_usd: 0.00013,
      mean_actual_cost_usd: 0, token_range: [1000, 1000], mean_model_s: 0.001,
      stop_reasons: {}, failure_types: {}, retries: 0, permission_denials: 0,
      approvals_requested: 0, run_ids: matching.map((run) => run.run_id),
    };
  }));
  const report: Report = {
    eval_id: "full-v1", description: "FAKE structural fixture", repeats: 3,
    generated_at: "2026-01-01T00:00:00+00:00", model: "FAKE-MODEL-FOR-TESTING", provider: "openrouter",
    certified_only: true, complete: false, certified_runs: 2, execution_digest: "1".repeat(64),
    certification_stamp: stamp, conclusion: "FAKE_UNSUPPORTED_WINNER",
    failure_types: { success: 1, checker_failure: 1 }, statistical_notes: [],
    notional_pricing: { input_per_mtok_usd: 0.1, output_per_mtok_usd: 0.4, label: "FAKE prices" },
    progress: { cells: 90, runs_total: 270, runs_done: 2, requests_per_run: 6,
      requests_remaining: 1608, days_remaining: 32.16 },
    cells, comparisons: [],
  };
  return { report, runs, tasks, configs };
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("evidence integrity", () => {
  it("accepts an internally consistent incomplete snapshot without pretending it is complete", () => {
    const data = fixture();
    expect(validateData(data.report, data.runs, data.tasks, data.configs).report.certified_runs).toBe(2);
  });

  it("rejects a snapshot that claims completion before all three repeats exist", () => {
    const data = fixture();
    data.report.complete = true;
    expect(() => validateData(data.report, data.runs, data.tasks, data.configs)).toThrow();
  });

  it("rejects duplicated or stale evidence instead of silently counting it twice", () => {
    const duplicate = fixture();
    duplicate.runs.push(duplicate.runs[0]);
    expect(() => validateData(duplicate.report, duplicate.runs, duplicate.tasks, duplicate.configs)).toThrow();
    const stale = fixture();
    stale.runs[0].certified_version = "0.1.0+stale";
    expect(() => validateData(stale.report, stale.runs, stale.tasks, stale.configs)).toThrow();
  });

  it("does not display an unsupported conclusion from an incomplete report", () => {
    const html = renderToStaticMarkup(<Findings data={fixture()} />);
    expect(html).toContain("Not enough evidence.");
    expect(html).not.toContain("FAKE_UNSUPPORTED_WINNER");
  });

  it("distinguishes an empty cell from zero successes", () => {
    const data = fixture();
    expect(cellValue(data.report.cells.find((cell) => cell.n === 0)!, "success")).toBe("Pending");
    expect(cellValue(data.report.cells.find((cell) => cell.n === 1 && cell.passes === 0)!, "success")).toBe("0/1");
  });

  it("filters on checker outcome, not the superficially reassuring stop reason", () => {
    const data = fixture();
    data.runs[0].stop_reason = "max_steps";
    expect(filterRuns(data.runs, "T01", "", "pass").map((run) => run.run_id)).toEqual(["a".repeat(32)]);
    expect(filterRuns(data.runs, "", "", "fail").map((run) => run.run_id)).toEqual(["b".repeat(32)]);
  });

  it("chooses the same task and repeat without claiming paired seeds", () => {
    const data = fixture();
    data.runs[0].repeat_idx = 1;
    const matching = { ...data.runs[1], run_id: "c".repeat(32), repeat_idx: 1 };
    data.runs.push(matching);
    const result = chooseComparison(data, "T01");
    expect(result.left?.repeat_idx).toBe(1);
    expect(result.right?.run_id).toBe(matching.run_id);
    expect(chooseComparison(data, "T02").left).toBeUndefined();
  });
});

describe("static routing and output safety", () => {
  it("keeps static data paths relative to the build base and drops API query filters", () => {
    expect(resolveUrl("/api/runs?task_id=T01", true)).toMatch(/\/data\/api\/runs\.json$/);
    expect(parseRoute("#/runs?task=T02").params.get("task")).toBe("T02");
    expect(runLink("javascript:FAKE()")).toBe("#/runs");
  });

  it.each(["https://example.invalid/api/runs", "/api/../.env", "/api/%2e%2e/.env", "/api/%ZZ", "/api/\\FAKE"])(
    "rejects an invalid data path: %s", (path) => {
      expect(() => resolveUrl(path, true)).toThrow(ApiError);
    },
  );

  it("paginates local API data instead of losing runs beyond the first 200", async () => {
    const data = fixture();
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(Array(200).fill(data.runs[0]))))
      .mockResolvedValueOnce(new Response(JSON.stringify([data.runs[1]])));
    vi.stubGlobal("fetch", fetcher);
    expect(await getRunIndex("/api/runs?eval_id=full-v1")).toHaveLength(201);
    expect(fetcher.mock.calls[1][0]).toContain("offset=200");
  });

  it("renders model text as text, never executable markup", () => {
    const item: TimelineItem = { seq: 1, kind: "model_call", purpose: "act", status: "ok",
      latency_ms: 1, prompt_tokens: 1, completion_tokens: 1, est_prompt_tokens: 1,
      content: "<img src=x onerror=FAKE()>", tool_calls: [], error: null };
    const html = renderToStaticMarkup(<TimelineView items={[item]} />);
    expect(html).toContain("&lt;img");
    expect(html).not.toContain("<img src=x");
  });
});
