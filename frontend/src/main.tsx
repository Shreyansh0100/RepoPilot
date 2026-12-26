import { useState, useEffect, useRef, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  PanelLeft,
  ChevronRight,
  Sun,
  Moon,
  Plus,
  Search,
  Settings2,
  History,
  BrainCircuit,
  SquareTerminal,
  FolderGit2,
  GitBranch,
  Database,
  LoaderCircle,
  Play,
  Box,
  ArrowRight,
  ArrowLeft,
  RefreshCw,
  Server,
  BookOpen,
  Activity,
  ArrowUpRight,
  Menu,
  Info,
} from "lucide-react";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import {
  get,
  sample,
  stream,
  type Job,
  type Status,
  type Run,
  type Step,
  type RecordRow,
  type Lesson,
} from "./api";
import { Badge, Dialog, RunView, Timeline, words } from "./RunView";
import "./style.css";

const nav = [
  ["Run inspector", SquareTerminal],
  ["Run history", History],
  ["Memory", BrainCircuit],
] as const;
const scope = (x: string) =>
  x.includes("demo") ? "Demo workspace" : "Repository · " + x.slice(0, 8);
const date = (x: string) =>
  new Date(x).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Unable to connect";
type Day = {
  day: string;
  runs: number;
  ready: number;
  sandbox: number;
  recalled: number;
};
function Analytics({ days }: { days: Day[] }) {
  const max = Math.max(...days.map((d) => d.runs), 1);
  return (
    <section className="analytics">
      <div>
        <h3>Activity · 14 days</h3>
        <div className="chart">
          {days.map((d) => (
            <span
              key={d.day}
              title={d.day + " · " + d.runs + " runs"}
              style={{ height: Math.max(4, (d.runs / max) * 100) + "%" }}
            />
          ))}
        </div>
      </div>
      {(
        [
          ["runs", "Runs"],
          ["ready", "Proposals ready"],
          ["sandbox", "Sandbox enabled"],
          ["recalled", "With recall"],
        ] as const
      ).map(([k, label]) => (
        <div key={k}>
          <small>{label}</small>
          <b>{days.reduce((n, d) => n + d[k], 0)}</b>
        </div>
      ))}
    </section>
  );
}
function Compose({
  initial,
  info,
  submit,
  close,
}: {
  initial: Job;
  info?: Status;
  submit: (j: Job) => void;
  close: () => void;
}) {
  const [job, set] = useState<Job>({
    ...initial,
    provider: initial.provider ?? info?.default_provider ?? "openai",
    consent: false,
  });
  const [importNote, note] = useState("");
  const [pending, pendingSet] = useState(false);
  const patch = (change: Partial<Job>) =>
    set((x) => ({ ...x, consent: false, ...change }));
  const reviewed =
    job.url.replace(/\/$/, "").replace(/\.git$/, "") ===
    info?.cases?.sample?.url;
  const docker =
    !info?.hosted &&
    (job.provider !== "gemini" || job.source === "demo" || reviewed);
  async function loadIssue() {
    pendingSet(true);
    note("");
    try {
      const data = await get<{
        url: string;
        issue: string;
        shortened: boolean;
      }>("issue?url=" + encodeURIComponent(job.url.trim()));
      patch({ url: data.url, issue: data.issue, sandbox: false });
      note(
        data.shortened
          ? "Trimmed to 500 characters. Review the task before sending."
          : "Review the imported text before sending.",
      );
    } catch (e) {
      note(errorText(e));
    } finally {
      pendingSet(false);
    }
  }
  const live = job.source !== "demo";
  const google = live && job.provider === "gemini";
  const allowed = google
    ? info?.gemini_enabled && job.source === "github"
    : info?.live;
  return (
    <Dialog title="New run" close={close}>
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (live && (!allowed || !job.consent)) return;
          if (pending) return;
          submit({
            ...job,
            target: google && job.source==="github" ? job.target : undefined,
            sandbox: docker && job.sandbox,
            save_public: google && job.persist,
            iterative: google && job.source === "github" && !info?.hosted && !!job.iterative,
            semantic: google && !!job.semantic,
            resume: google && !!job.resume,
          });
        }}
      >
        <h3>Repository source</h3>
        <div className="segments">
          {(["demo", "local", "github"] as const).map((x) => (
            <button
              type="button"
              className={job.source === x ? "sel" : ""}
              key={x}
              disabled={info?.hosted && x === "local"}
              onClick={() =>
                patch({
                  source: x,
                  sandbox: x === "demo" && !info?.hosted,
                  persist: false,
                  repairs: x === "demo" ? 2 : 1,
                  issue: x === "demo" ? sample.issue : live ? job.issue : "",
                  consent: false,
                })
              }
            >
              {x === "demo" ? "Demo" : x === "github" ? "GitHub" : "Local"}
            </button>
          ))}
        </div>
        {live && (
          <label className="row">
            Model provider
            <select
              value={job.provider}
              onChange={(e) =>
                patch({
                  provider: e.target.value as Job["provider"],
                  consent: false,
                  persist: false,
                  sandbox: false,
                })
              }
            >
              <option value="gemini">
                Gemini {info?.gemini_enabled ? "" : "· Off"}
              </option>
              <option value="openai">OpenAI {info?.live ? "" : "· Off"}</option>
            </select>
          </label>
        )}
        {job.source === "github" ? (
          <>
            <div className="presets">
              <small>Load an example</small>
              {Object.entries(info?.cases || {}).map(([name, c]) => (
                <button
                  type="button"
                  className="outline"
                  key={name}
                  onClick={() =>
                    patch({
                      url: c.url,
                      issue: c.issue,
                      sandbox: false,
                      repairs: 1,
                      consent: false,
                    })
                  }
                >
                  {name === "sample" ? "PyPA sample" : "Requests"}
                </button>
              ))}
            </div>
            <input
              required
              aria-label="Repository or issue URL"
              placeholder="Paste a public GitHub repo or issue URL"
              value={job.url}
              onChange={(e) =>
                patch({ url: e.target.value, sandbox: false, consent: false })
              }
              type="url"
              disabled={pending}
            />
            {job.url.includes("/issues/") && (
              <button
                className="outline"
                type="button"
                disabled={pending}
                onClick={loadIssue}
              >
                {pending ? "Loading…" : "Import issue"}
              </button>
            )}
            {importNote && <p role="status">{importNote}</p>}
          </>
        ) : (
          <p className="source">
            <FolderGit2 />
            {live
              ? info?.local + " · committed HEAD"
              : "session-service · scripted responses"}
          </p>
        )}
        <label>
          Issue
          <textarea
            rows={3}
            maxLength={500}
            required
            readOnly={!live}
            value={job.issue}
            onChange={(e) => patch({ issue: e.target.value, consent: false })}
          />
        </label>
        {google && job.source === "github" && (
          <div className="searchModes">
            <label className="row">
              <Search /> Targeted Python repair
              <input type="checkbox" checked={!!job.target} onChange={e=>patch({target:e.target.checked?{path:"",selection:""}:undefined,repairs:Math.min(job.repairs,2),iterative:false,semantic:false,resume:false})}/>
            </label>
            {job.target && <>
              <label>Python file<input required maxLength={300} placeholder="src/sessions.py" value={job.target.path}
                onChange={e=>patch({target:{...job.target!,path:e.target.value}})}/></label>
              <label>Function, line range or exact whole lines<textarea required maxLength={3000} rows={3} placeholder="Session.valid or 24-38" value={job.target.selection}
                onChange={e=>patch({target:{...job.target!,selection:e.target.value}})}/></label>
              <small>Only this selection can change. Include expected behavior in the issue. Related public code may be sent to Gemini. Review any alternate location before submitting a new run.</small>
              {job.target.commit && <small>Confirming against commit {job.target.commit.slice(0,10)}</small>}
            </>}
            {!job.target && <>
            {!info?.hosted && <>
              <label className="row">
                <Search /> Investigate Python code
                <input type="checkbox" checked={!!job.iterative}
                  onChange={(e) => patch({ iterative: e.target.checked, semantic: false, resume: false })} />
              </label>
              <small>Gemini can request public excerpts over several rounds. Uses local GrepAI when indexed. Up to 10 model requests per run.</small>
            </>}
            <label className="row">
              <Search />
              Semantic reranking
              <input
                type="checkbox"
                disabled={!!job.iterative}
                checked={!!job.semantic}
                onChange={(e) => patch({ semantic: e.target.checked })}
              />
            </label>
            <small>
              Send up to 24 candidate snippets and the issue in one Gemini
              embedding batch.
            </small>
            <label className="row">
              <RefreshCw />
              Reuse unfinished stages
              <input
                type="checkbox"
                disabled={!!job.iterative}
                checked={!!job.resume}
                onChange={(e) => patch({ resume: e.target.checked })}
              />
            </label>
            <small>
              Cache public code locally and reuse matching successful model
              replies for up to 24 hours. Tests run again.
            </small></>}
          </div>
        )}
        <label className="row">
          <Box />
          Run Python tests in Docker
          <input
            type="checkbox"
            checked={docker && job.sandbox}
            disabled={!docker}
            onChange={(e) => patch({ sandbox: e.target.checked })}
          />
        </label>
        <label className="row">
          <Database />
          Save history & recall memory
          <input
            type="checkbox"
            checked={job.persist}
            disabled={info?.postgres !== "ready"}
            onChange={(e) => patch({ persist: e.target.checked })}
          />
        </label>
        <label className="row">
          <RefreshCw />
          Repair limit
          <select
            value={job.repairs}
            onChange={(e) => patch({ repairs: +e.target.value })}
          >
            {(job.target ? [0,1,2] : [0, 1, 2, 3]).map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        {google && !docker && (
          <p className="muted">
            {info?.hosted
              ? "Hosted runs are static previews."
              : "Choose PyPA sample for Docker. Other public repositories use static review."}
          </p>
        )}
        {docker && job.sandbox && (
          <p>
            Use reviewed Python repositories only. Docker runs the proposed
            tests in the Phase 6 image.
          </p>
        )}
        {live &&
          (!allowed || !info ? (
            <p className="notice">
              {google
                ? "Use GitHub and launch with bash start_gemini.sh --only studio. Public code only."
                : "OpenAI is off. Choose Demo or start an authorized session."}
            </p>
          ) : (
            <label className="consent">
              <input
                required
                type="checkbox"
                checked={job.consent}
                onChange={(e) => patch({ consent: e.target.checked })}
              />
              {google ? (
                <>
                  I verified Free Tier and consent to send this public issue and
                  source excerpts to {info.gemini_model} (up to{" "}
                  {Math.min(10, info.request_limit)} requests). Google may
                  review content.{" "}
                  {docker && job.sandbox
                    ? "Includes Docker failure excerpts."
                    : "Static preview only."}{" "}
                  {job.persist ? "Save history and recall relevant paths." : ""}{" "}
                  {job.semantic ? "Includes the embedding batch." : ""}
                </>
              ) : (
                <>
                  I authorize up to {info.request_limit} paid model requests to{" "}
                  {info.model} with this issue, source excerpts, relevant memory
                  and failure output.
                </>
              )}
            </label>
          ))}
        <footer>
          <button type="button" className="outline" onClick={close}>
            Cancel
          </button>
          <button
            className="primary"
            disabled={(live && (!allowed || !job.consent)) || !job.issue.trim()}
          >
            <Play />
            Start run
          </button>
        </footer>
      </form>
    </Dialog>
  );
}

type Metrics = {
  active: boolean;
  counts: Record<string, number>;
  recent: { trace_id: string; outcome: string; ms: number; steps: Step[] }[];
};
function RuntimePanel() {
  const [metrics, setMetrics] = useState<Metrics>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let mounted = true;
    const update = () =>
      get<Metrics>("metrics")
        .then((data) => {
          if (mounted) {
            setMetrics(data);
            setFailed(false);
          }
        })
        .catch(() => {
          if (mounted) setFailed(true);
        });
    void update();
    const timer = window.setInterval(update, 5000);
    return () => {
      mounted = false;
      window.clearInterval(timer);
    };
  }, []);
  if (failed) return <p>Session metrics unavailable</p>;
  if (!metrics) return <p>Reading session metrics…</p>;
  const last = metrics.recent[0];
  const counts = metrics.counts;
  return (
    <section className="runtimePanel">
      <h3>
        Session activity <small>{metrics.active ? "Running" : "Idle"}</small>
      </h3>
      <div>
        {[
          ["Started", counts.started],
          ["Ready", counts.proposal_ready],
          ["Errors", (counts.failed || 0) + (counts.timeout || 0)],
          ["Cancelled", counts.cancelled],
        ].map(([label, value]) => (
          <span key={label}>
            <strong>{value || 0}</strong>
            {label}
          </span>
        ))}
      </div>
      {last && (
        <details>
          <summary>
            Latest trace · {last.trace_id.slice(0, 8)} · {last.ms} ms
          </summary>
          <code>{last.trace_id}</code>
          {last.steps.map((s, i) => (
            <p key={i} className="row">
              {s.agent} · {s.outcome}
              <b>{s.ms} ms</b>
            </p>
          ))}
        </details>
      )}
    </section>
  );
}
function App() {
  const [days, setDays] = useState<Day[]>([]);
  const [page, change] = useState("Run inspector"),
    [modal, open] = useState(""),
    [theme, choose] = useState(localStorage.getItem("rp-theme") || "dark");
  const [info, status] = useState<Status>(),
    [historyRows, setRows] = useState<RecordRow[]>([]),
    [memory, lessons] = useState<Lesson[]>([]),
    [offset, setOffset] = useState(0);
  const [problem, warn] = useState(""),
    [storageError, setErr] = useState(""),
    [job, update] = useState(sample),
    [run, finish] = useState<Run>(),
    [active, focus] = useState(""),
    [steps, record] = useState<Step[]>([]),
    [busy, loading] = useState(true),
    [commit, pin] = useState(""),
    [seq, bump] = useState(0);
  const [detail, show] = useState<RecordRow>(),
    [q, filter] = useState(""),
    [collapsed, collapse] = useState(false),
    [mobile, menu] = useState(false),
    [refreshing, refresh] = useState(false);
  const ctrl = useRef<AbortController | null>(null);
  const sessions = useRef<{ job: Job; result: Run; steps: Step[] }[]>([]);
  const close = () => open("");
  const navigate = (p: string) => {
    change(p);
    menu(false);
    filter("");
    close();
    setOffset(0);
  };
  async function reload(start = 0) {
    refresh(true);
    setErr("");
    try {
      const data = await get<Status>("status");
      status(data);
      if (data.postgres !== "ready") {
        setErr(
          "History is offline. Start PostgreSQL with the Phase 7 Compose file.",
        );
        return;
      }
      const [rows, notes, series] = await Promise.all([
        get<RecordRow[]>("runs?offset=" + start),
        get<Lesson[]>("memory"),
        get<Day[]>("activity"),
      ]);
      setDays(series);
      setRows(rows);
      lessons(notes);
      setOffset(start);
    } catch (e) {
      setErr(errorText(e));
    } finally {
      refresh(false);
    }
  }
  async function execute(next: Job) {
    if (ctrl.current) return;
    navigate("Run inspector");
    update(next);
    warn("");
    pin("");
    finish(undefined);
    loading(true);
    record([]);
    focus("");
    bump((n) => n + 1);
    const c = new AbortController();
    ctrl.current = c;
    const path: Step[] = [];
    try {
      await stream(next, c.signal, (e) => {
        if (e.type === "snapshot") pin(e.commit);
        if (e.type === "start") focus(e.agent);
        if (e.type === "step") {
          path.push(e);
          record([...path]);
          focus("");
        }
        if (e.type === "done") {
          finish(e.result);
          sessions.current = [
            { result: e.result, steps: path, job: next },
            ...sessions.current,
          ].slice(0, 5);
          if (next.persist) void reload();
        }
      });
    } catch (e) {
      warn(
        c.signal.aborted
          ? "Run stopped. No changes were applied."
          : errorText(e),
      );
    } finally {
      loading(false);
      focus("");
      ctrl.current = null;
    }
  }
  function inspect(i: number) {
    if (ctrl.current) return;
    const r = sessions.current[i];
    finish(r.result);
    update(r.job);
    record(r.steps);
    pin(r.result.commit);
    warn("");
    bump((n) => n + 1);
    navigate("Run inspector");
  }
  async function historyDetail(id: string) {
    open("details");
    show(undefined);
    try {
      show(await get<RecordRow>("runs/" + id));
    } catch (e) {
      setErr(errorText(e));
      close();
    }
  }
  useEffect(() => {
    void reload();
    void execute(sample);
    const keys = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        filter("");
        open("search");
      }
      if (e.key === "Escape") menu(false);
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("rp-theme", theme);
  }, [theme]);
  useEffect(() => {
    document.title = page + " · RepoPilot";
  }, [page]);
  const matches = (s: string) => s.toLowerCase().includes(q.toLowerCase());
  const rows = historyRows.filter((r) =>
    matches([r.id, r.commit_sha, scope(r.scope), words(r.status)].join(" ")),
  );
  const newRun = () => {
    menu(false);
    open("new");
  };
  const indicator = info?.postgres === "ready" && info?.redis === "ready";
  const themeSwitch = () => choose(theme === "dark" ? "light" : "dark");
  return (
    <div
      className={
        "app " + (collapsed ? "collapsed " : "") + (mobile ? "mobile" : "")
      }
    >
      {mobile && (
        <button
          className="shade"
          aria-label="Close sidebar"
          onClick={() => menu(false)}
        />
      )}
      <aside>
        <div className="brand">
          <img src="/studio/mark.svg" alt="" />
          RepoPilot
          <button
            className="icon"
            title="Collapse sidebar"
            onClick={() => {
              collapse(true);
              menu(false);
            }}
          >
            <PanelLeft />
          </button>
        </div>
        <button
          className="searchButton"
          onClick={() => {
            filter("");
            open("search");
          }}
        >
          <Search />
          Search<span>⌘ K</span>
        </button>
        <small className="group">Workspace</small>
        {nav.map(([name, Icon]) => (
          <button
            className={"sideitem " + (page === name ? "chosen" : "")}
            key={name}
            onClick={() => {
              navigate(name);
              if (name !== "Run inspector") void reload();
            }}
          >
            <Icon />
            {name}
            {page === name && <i />}
          </button>
        ))}
        <small className="group">This session</small>
        {sessions.current.map((s, i) => (
          <button
            className={
              "runlink " +
              (page === nav[0][0] && run?.id === s.result.id ? "here" : "")
            }
            key={s.result.id}
            onClick={() => inspect(i)}
            disabled={busy}
          >
            <i className={"dot " + s.result.status} />
            <span>{s.job.issue}</span>
          </button>
        ))}
        {!sessions.current.length && (
          <p className="tiny">New runs appear here</p>
        )}
        <div className="spacer" />
        <button className="sideitem" onClick={() => open("guide")}>
          <BookOpen />
          Quick guide
        </button>
        <button
          className="sideitem"
          onClick={() => {
            open("settings");
            void reload();
          }}
        >
          <Settings2 />
          Settings
        </button>
        <button
          className="local"
          onClick={() => {
            open("settings");
            void reload();
          }}
        >
          <span className="avatar">
            <Server />
          </span>
          <span>
            <b>Local workspace</b>
            <small>
              <i className={"dot " + (!indicator ? "idle" : "")} />
              {indicator
                ? "Services online"
                : info
                  ? "Preview mode"
                  : "Connecting"}
            </small>
          </span>
          <ChevronRight />
        </button>
      </aside>
      <main>
        <div className="top">
          <button
            className="icon menu"
            aria-label="Open navigation"
            onClick={() => {
              collapse(false);
              menu(true);
            }}
          >
            <Menu />
          </button>
          <span className="crumb">Workspace</span>
          <ChevronRight className="crumb" />
          <b>{page}</b>
          <div className="spacer" />
          <button
            className="icon"
            aria-label="Toggle theme"
            title="Toggle theme"
            onClick={themeSwitch}
          >
            {theme === "dark" ? <Sun /> : <Moon />}
          </button>
          <div className="divider" />
          <button className="primary" disabled={busy} onClick={newRun}>
            <Plus />
            New run
          </button>
        </div>
        <div className="workspace">
          {page === "Run inspector" ? (
            problem ? (
              <section className="empty">
                <Info />
                {problem}
                <button className="outline" onClick={newRun}>
                  Configure run
                </button>
              </section>
            ) : (
              <>
              {run?.alternative && <section className="targetNotice">
                <strong>Review a different location</strong>
                <p>{run.hint}</p>
                <code>{run.alternative.path} · lines {run.alternative.selection}</code>
                <pre>{run.location_quote}</pre>
                <button type="button" className="outline" onClick={()=>{update({...job,target:run.alternative,consent:false});open("repeat")}}>Review and confirm new target</button>
                <small> No patch created. Close the form to cancel.</small>
              </section>}
              {run?.scope_check && <div className="targetNotice">Selected {run.scope_check.path} · lines {run.scope_check.lo}–{run.scope_check.hi}
              <small> {run.scope_check.tools.map(([k,t,n])=>k+" / "+t+" ("+n+")").join(" · ")}</small>
              {run.verification==="unexecuted" && <strong> · Proposed only — tests have not run</strong>}</div>}
              <RunView
                key={seq}
                run={run}
                steps={steps}
                loading={busy}
                job={job}
                current={active}
                commit={commit}
                onNew={() => open("repeat")}
                stop={() => ctrl.current?.abort()}
              /></>
            )
          ) : (
            <>
              <div className="pagehead">
                <div>
                  <h1>{page}</h1>
                  <p>
                    {page === "Memory"
                      ? "Tested file paths available for recall over the last 30 days."
                      : "Persisted workflows in this local workspace."}
                  </p>
                </div>
                <button className="outline" onClick={() => reload(offset)}>
                  <RefreshCw className={refreshing ? "spin" : ""} />
                  Refresh
                </button>
              </div>
              {storageError ? (
                <div className="notice">{storageError}</div>
              ) : page === "Memory" ? (
                <div className="cards">
                  {memory.map((m) => (
                    <button
                      className="lesson"
                      key={m.run_id}
                      onClick={() => historyDetail(m.run_id)}
                    >
                      <header>
                        <BrainCircuit />
                        {scope(m.scope)}
                        <div className="spacer" />
                        <ArrowUpRight />
                      </header>
                      <div>
                        {m.paths.map((p) => (
                          <code key={p}>{p}</code>
                        ))}
                        <p>
                          {m.attempts} attempts · {m.commit_sha.slice(0, 7)}
                        </p>
                        <small>{date(m.created_at)}</small>
                      </div>
                    </button>
                  ))}
                  {!memory.length && (
                    <section className="empty">
                      Run a saved sandbox workflow to learn tested file paths.
                    </section>
                  )}
                </div>
              ) : (
                <>
                  <Analytics days={days} />
                  <section className="listing">
                    <header>
                      <Search />
                      <input
                        aria-label="Filter current page"
                        placeholder="Filter this page by run, commit or status"
                        value={q}
                        onChange={(e) => filter(e.target.value)}
                      />
                    </header>
                    {rows.map((r) => (
                      <button
                        className="entry"
                        key={r.id}
                        onClick={() => historyDetail(r.id)}
                      >
                        <span>
                          <b>{scope(r.scope)}</b>
                          <small>
                            {r.id.slice(0, 8)} · {date(r.started_at)}
                          </small>
                        </span>
                        <span className="mono">
                          <GitBranch />
                          {r.commit_sha.slice(0, 7)}
                        </span>
                        <span>{r.attempts} attempts</span>
                        <Badge status={r.status} />
                        <ChevronRight />
                      </button>
                    ))}
                    {!rows.length && (
                      <div className="empty">No matching runs.</div>
                    )}
                  </section>
                  <footer>
                    <button
                      className="outline"
                      disabled={!offset}
                      onClick={() => reload(offset - 25)}
                    >
                      <ArrowLeft />
                      Previous
                    </button>
                    <button
                      className="outline"
                      disabled={historyRows.length < 25}
                      onClick={() => reload(offset + 25)}
                    >
                      Next
                      <ArrowRight />
                    </button>
                  </footer>
                </>
              )}
            </>
          )}
        </div>
      </main>
      {["new", "repeat"].includes(modal) && (
        <Compose
          initial={
            modal === "repeat"
              ? job
              : {
                  ...sample,
                  persist: info?.postgres === "ready",
                  sandbox: !info?.hosted,
                }
          }
          info={info}
          submit={execute}
          close={close}
        />
      )}
      {modal === "settings" && (
        <Dialog title="Workspace settings" close={close}>
          <button className="outline" onClick={themeSwitch}>
            <Sun />
            Use {theme === "dark" ? "light" : "dark"} theme
          </button>
          {info?.hosted && (
            <form method="post" action="/logout">
              <button className="outline">Sign out</button>
            </form>
          )}
          {Object.entries({
            PostgreSQL: info?.postgres,
            Redis: info?.redis,
            Deployment: info?.hosted ? "GitHub authenticated" : "Local",
            "Gemini session": info?.gemini_enabled ? info.gemini_model : "Off",
            "OpenAI access": info?.live ? info.model : "Off",
            "Local repository": info?.local,
          }).map(([k, v]) => (
            <p className="row" key={k}>
              {k}
              <b>{v || "Unknown"}</b>
            </p>
          ))}
          <RuntimePanel />
          <p>
            To change the local repository, restart Studio with the{" "}
            <code>--repo</code> option. Session metrics reset on restart.
          </p>
        </Dialog>
      )}
      {modal === "guide" && (
        <Dialog title="Quick guide" close={close}>
          <h3>Explore a run</h3>
          <p>
            The opening demo uses a temporary Git repository, scripted model
            responses and static checks. Select any agent to inspect its work.
          </p>
          <h3>Verify a proposal</h3>
          <p>
            Choose New run and enable Docker to execute regression tests. A
            failing baseline demonstrates the original bug. A passing candidate
            confirms the proposed edit passed that test.
          </p>
          <h3>Keep a record</h3>
          <p>
            Saved history contains metadata and agent events. Full code stays in
            this browser session for the last five runs. Export JSON to keep a
            private copy before refreshing.
          </p>
        </Dialog>
      )}
      {modal === "search" && (
        <Dialog title="Search workspace" close={close}>
          <input
            autoFocus
            placeholder="Find a view or session run…"
            value={q}
            onChange={(e) => filter(e.target.value)}
          />
          {nav.map(
            ([label, Icon]) =>
              matches(label) && (
                <button
                  className="sideitem"
                  key={label}
                  onClick={() => navigate(label)}
                >
                  <Icon />
                  {label}
                </button>
              ),
          )}
          {sessions.current.map(
            (s, i) =>
              matches(s.job.issue) && (
                <button
                  className="sideitem"
                  key={s.result.id}
                  disabled={busy}
                  onClick={() => inspect(i)}
                >
                  <Activity />
                  {s.job.issue}
                </button>
              ),
          )}
        </Dialog>
      )}
      {modal === "details" && (
        <Dialog title="Saved workflow" close={close}>
          {detail ? (
            <>
              <Badge status={detail.status} />
              <p className="mono">{detail.id}</p>
              <p>
                {scope(detail.scope)} · {date(detail.started_at)} ·{" "}
                {detail.recalled} recalled
              </p>
              <p>
                Metadata only ·{" "}
                {detail.sandbox ? "Sandbox enabled" : "Static checks"} · Cache{" "}
                {detail.cache}
              </p>
              {detail.error_code && <p>{detail.error_code}</p>}
              <Timeline steps={detail.events || []} />
            </>
          ) : (
            <LoaderCircle className="spin" />
          )}
        </Dialog>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
