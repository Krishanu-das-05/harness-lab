import { Component, useEffect, useMemo, useSyncExternalStore } from "react";
import type { ErrorInfo, ReactNode } from "react";
import { getRunIndex, useApi } from "./api";
import { ErrorBox, Loading } from "./components/ui";
import { EVAL, parseRoute, SOURCE, validateData } from "./model";
import { Overview } from "./pages/Overview";
import { Results } from "./pages/Results";
import { Runs } from "./pages/Runs";
import { RunPage } from "./pages/Run";
import { Compare } from "./pages/Compare";
import { Failures } from "./pages/Failures";
import type { Config, Report, RunSummary, Task } from "./types";

const subscribe = (notify: () => void) => {
  window.addEventListener("hashchange", notify);
  return () => window.removeEventListener("hashchange", notify);
};
const snapshot = () => window.location.hash;

class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(_error: Error, _info: ErrorInfo) { /* Never expose raw data/stack traces. */ }
  render() {
    return this.state.failed ? <div className="page-error">
      <h1>The evidence could not be displayed.</h1>
      <p>The snapshot may be out of date. Reload to try again; no model request is made.</p>
      <button onClick={() => window.location.reload()}>Reload the snapshot</button>
    </div> : this.props.children;
  }
}

export function App() {
  const hash = useSyncExternalStore(subscribe, snapshot, () => "#/");
  const route = useMemo(() => parseRoute(hash), [hash]);
  const report = useApi<Report>(`/api/evals/${EVAL}/report`);
  const runs = useApi<RunSummary[]>(`/api/runs?eval_id=${EVAL}`, getRunIndex);
  const tasks = useApi<Task[]>("/api/tasks");
  const configs = useApi<Config[]>("/api/configs");
  const loaded = report.data && runs.data && tasks.data && configs.data;
  const error = report.error || runs.error || tasks.error || configs.error;
  const data = useMemo(() => {
    if (!report.data || !runs.data || !tasks.data || !configs.data) return null;
    try { return validateData(report.data, runs.data, tasks.data, configs.data); }
    catch { return null; }
  }, [report.data, runs.data, tasks.data, configs.data]);
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "instant" });
    document.title = `${route.path === "/" ? "Harness Lab" :
      route.path.startsWith("/run") ? "Run Explorer" :
      route.path.slice(1).replace(/^\w/, (c) => c.toUpperCase())} / Harness Lab`;
  }, [route.path]);
  const pages = [
    ["/", "Overview"], ["/results", "Results"], ["/runs", "Run explorer"],
    ["/compare", "Compare"], ["/failures", "Failure log"],
  ];
  let page: ReactNode;
  if (error) page = <div className="page-error"><p className="eyebrow">Snapshot unavailable</p>
    <h1>The lab is here.<br />The data is not.</h1><ErrorBox error={error} />
    <p>Rebuild the static snapshot with <code>uv run harness export --plan evals/full-v1.toml</code>.</p>
    <button onClick={() => window.location.reload()}>Try again</button></div>;
  else if (!loaded) page = <div className="page-error"><Loading what="Opening the lab notebook" /></div>;
  else if (!data) page = <div className="page-error"><h1>Snapshot verification failed.</h1>
    <p>The report and recordings do not agree. No results are shown.</p></div>;
  else if (route.path === "/") page = <Overview data={data} />;
  else if (route.path === "/results") page = <Results data={data} />;
  else if (route.path === "/runs") page = <Runs key={hash} data={data} params={route.params} />;
  else if (/^\/run\/[a-f0-9]{32}$/.test(route.path)) {
    page = <RunPage key={route.path} id={route.path.slice(5)} data={data} />;
  } else if (route.path === "/compare") page = <Compare key={hash} data={data} params={route.params} />;
  else if (route.path === "/failures") page = <Failures data={data} />;
  else page = <div className="page-error"><p className="eyebrow">404 / No such experiment</p>
    <h1>That page is outside the lab.</h1><a className="button primary" href="#/">Back to the overview</a></div>;
  return <Boundary>
    <a className="skip-link" href="#main" onClick={(event) => {
      event.preventDefault(); document.getElementById("main")?.focus();
    }}>Skip to content</a>
    <header className="site-header">
      <div className="header-inner">
        <a className="brand" href="#/" aria-label="Harness Lab home">
          <svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true">
            <path d="M5 4v22M25 4v22M5 15h20" fill="none" stroke="currentColor" strokeWidth="3" />
            <circle cx="15" cy="15" r="5" fill="var(--orange)" />
          </svg>
          <span>Harness<span className="brand-serif">Lab</span><small>An agent engineering field study</small></span>
        </a>
        <nav aria-label="Main navigation">{pages.map(([path, name]) =>
          <a key={path} href={`#${path}`} aria-current={route.path === path ||
            (path === "/runs" && route.path.startsWith("/run/")) ? "page" : undefined}>{name}</a>)}</nav>
        <a className="source-link" href={SOURCE} aria-label="View source on GitHub">Source <span aria-hidden="true">&nearr;</span></a>
      </div>
    </header>
    <div className={`collection-strip ${data?.report.complete ? "complete" : ""}`}>
      <div><span className="status-dot" />{data ? <>
        <strong>{data.report.complete ? "Collection complete" : "Collection in progress"}</strong>
        <span>{data.report.certified_runs} / 270 replay-certified</span>
        <span className="strip-note">{data.report.complete ? "Full dataset; uncertainty still applies." : "Observations are not conclusions."}</span>
      </> : <span>Opening the static evidence snapshot</span>}<span className="strip-right">NO LIVE MODEL CALLS</span></div>
    </div>
    <main id="main" tabIndex={-1}>{page}</main>
    <footer className="site-footer">
      <div><a className="footer-brand" href="#/">Harness Lab</a><p>Change the harness. Keep the question honest.</p></div>
      <div><a href={`${SOURCE}/blob/main/docs/walkthrough.md`}>Technical walkthrough</a>
        <a href={`${SOURCE}/blob/main/docs/audit.md`}>Audit & limitations</a><a href={SOURCE}>Code & reproduction</a></div>
      <p className="footer-proof">Static JSON. No keys. No inference.<br />
        {data ? `Execution ${data.report.execution_digest.slice(0, 12)} | snapshot ${new Date(data.report.generated_at).toLocaleDateString("en-GB")}` : "Evidence-first agent engineering."}</p>
    </footer>
  </Boundary>;
}
