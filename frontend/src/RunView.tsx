import {
  useState,
  useMemo,
  useEffect,
  useRef,
  type CSSProperties,
  type ReactNode,
} from "react";
import {
  ListChecks,
  FolderGit2,
  ScanSearch,
  Code2,
  FlaskConical,
  ShieldCheck,
  Check,
  Clock3,
  GitCommitHorizontal,
  ChevronDown,
  Copy,
  FileCode2,
  BookOpen,
  GitCompareArrows,
  Activity,
  Workflow,
  Maximize2,
  Minimize2,
  RotateCcw,
  AlertCircle,
  Download,
  ArrowLeftRight,
  Rows3,
  ChevronRight,
  X,
  CircleCheck,
  LoaderCircle,
  CheckCheck,
  History,
  ArrowUpRight,
} from "lucide-react";
import Prism from "prismjs";
import "prismjs/components/prism-python";
import { diffLines } from "diff";
import type { Run, Step, Job } from "./api";

export const agents = [
  {
    id: "planner",
    label: "Planner",
    icon: ListChecks,
    color: "#b194ff",
    role: "Builds a search plan from the issue and prior memory.",
  },
  {
    id: "repository",
    label: "Repository",
    icon: FolderGit2,
    color: "#69abff",
    role: "Retrieves matching excerpts from the pinned commit.",
  },
  {
    id: "investigator",
    label: "Investigator",
    icon: ScanSearch,
    color: "#59d4db",
    role: "Connects the diagnosis to numbered source excerpts.",
  },
  {
    id: "solution",
    label: "Solution",
    icon: Code2,
    color: "#bb92ff",
    role: "Proposes exact edits and revises them after feedback.",
  },
  {
    id: "testing",
    label: "Testing",
    icon: FlaskConical,
    color: "#f8b666",
    role: "Checks edits, designs regression tests and optionally runs Docker.",
  },
  {
    id: "reviewer",
    label: "Reviewer",
    icon: ShieldCheck,
    color: "#55d6a2",
    role: "Evaluates correctness, scope and regression coverage.",
  },
];
export const time = (ms: number) =>
  ms < 1
    ? "<1ms"
    : ms >= 1000
      ? (ms / 1000).toFixed(2) + "s"
      : Math.round(ms) + "ms";
export const words = (x: string) => x.replaceAll("_", " ");
export function Badge({ status }: { status: string }) {
  return (
    <span className={"badge " + status}>
      {status === "proposal_ready" ? (
        <CircleCheck />
      ) : status === "running" ? (
        <LoaderCircle className="spin" />
      ) : (
        <AlertCircle />
      )}
      {words(status)}
    </span>
  );
}
export function Dialog({
  title,
  close,
  children,
  wide = false,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={wide ? "wide" : ""}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div>
        <header>
          <h2>{title}</h2>
          <button className="icon" aria-label="Close" onClick={close}>
            <X />
          </button>
        </header>
        <div className="body">{children}</div>
      </div>
    </dialog>
  );
}
function CopyButton({
  text,
  label = "Copy",
}: {
  text: string;
  label?: string;
}) {
  const [ok, set] = useState(false);
  return (
    <button
      className="icon"
      title={ok ? "Copied" : label}
      aria-label={label}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          set(true);
          setTimeout(() => set(false), 1500);
        } catch {
          window.prompt(label, text);
        }
      }}
    >
      {ok ? <CheckCheck /> : <Copy />}
    </button>
  );
}
function AgentMap({
  steps,
  active,
  inspect,
  big = false,
}: {
  steps: Step[];
  active: string;
  inspect: (agent: string) => void;
  big?: boolean;
}) {
  const retry = steps.filter((s) => s.outcome === "repair");
  return (
    <div className={"map " + (big ? "big" : "")}>
      <div className="track">
        {agents.map(({ id, label, icon: Icon, color }, i) => {
          const visits = steps.filter((s) => s.agent === id),
            last = visits.at(-1),
            on = active === id;
          return (
            <button
              key={id}
              style={{ "--tone": color } as CSSProperties}
              className={
                "node " + (on ? "on" : !last ? "pending" : last.outcome)
              }
              onClick={() => inspect(id)}
            >
              {i < 5 && (
                <span className={"wire " + (visits.length ? "completed" : "")}>
                  <ChevronRight />
                </span>
              )}
              <span className="plate">
                <Icon />
                {on ? (
                  <i>
                    <LoaderCircle className="spin" />
                  </i>
                ) : (
                  last && (
                    <i>{last.outcome === "ok" ? <Check /> : <AlertCircle />}</i>
                  )
                )}
              </span>
              <b>{label}</b>
              <small>
                {on
                  ? "Working"
                  : !last
                    ? "Waiting"
                    : time(visits.reduce((a, b) => a + (b.ms || 0), 0))}
              </small>
            </button>
          );
        })}
      </div>
      {retry.length > 0 && (
        <div
          className={
            "loop " +
            (retry.every((s) => s.agent === "testing") ? "testLoop" : "")
          }
        >
          <span />
          <RotateCcw />
          {retry.length} repair{retry.length === 1 ? "" : "s"}
          <span />
        </div>
      )}
    </div>
  );
}
function highlight(text: string, py = true) {
  return (
    <span
      dangerouslySetInnerHTML={{
        __html: Prism.highlight(
          text,
          py ? Prism.languages.python : Prism.languages.javascript,
          py ? "python" : "javascript",
        ),
      }}
    />
  );
}
function Source({
  code,
  start = 1,
  py = true,
}: {
  code: string;
  start?: number;
  py?: boolean;
}) {
  return (
    <div className="code">
      {code
        .trimEnd()
        .split("\n")
        .map((line, i) => (
          <div key={i}>
            <em>{start + i}</em>
            <code>{highlight(line, py)}</code>
          </div>
        ))}
    </div>
  );
}
type Line = { value: string; left?: number; right?: number; kind: string };
function rows(a: string, b: string) {
  let l = 0,
    r = 0;
  const all: Line[] = [];
  for (const part of diffLines(a, b)) {
    const lines = part.value.replace(/\n$/, "").split("\n");
    for (const value of lines)
      all.push({
        value,
        left: part.added ? undefined : ++l,
        right: part.removed ? undefined : ++r,
        kind: part.added ? "plus" : part.removed ? "minus" : "",
      });
  }
  return all;
}
// Align replacements and pad one-sided edits so line numbers stay comparable.
function align(lines: Line[]) {
  const left: Line[] = [],
    right: Line[] = [];
  const pad = () => {
    while (left.length !== right.length)
      (left.length < right.length ? left : right).push({ kind: "", value: "" });
  };
  for (const line of lines) {
    if (!line.kind) pad();
    if (line.left) left.push(line);
    if (line.right) right.push(line);
  }
  pad();
  return { left, right };
}
function Diff({
  file,
  split,
}: {
  file: Run["changes"][number];
  split: boolean;
}) {
  const lines = useMemo(() => rows(file.before, file.after), [file]);
  const [open, set] = useState(true);
  const aligned = useMemo(() => align(lines), [lines]);
  const panes = useRef<(HTMLDivElement | null)[]>([]);
  const render = (side: "left" | "right" | "all") => (
    <div
      className="code"
      ref={(element) => {
        panes.current[side === "left" ? 0 : 1] = element;
      }}
      onScroll={(e) => {
        if (side === "all") return;
        const other = panes.current[side === "left" ? 1 : 0];
        if (other) other.scrollTop = e.currentTarget.scrollTop;
      }}
    >
      {(side === "all" ? lines : aligned[side]).map((l, i) => (
        <div key={i} className={l.kind}>
          {side !== "right" && <em>{l.left}</em>}
          {side !== "left" && <em>{l.right}</em>}
          <strong>{l.kind === "plus" ? "+" : l.kind ? "−" : " "}</strong>
          <code>{highlight(l.value, file.path.endsWith(".py"))}</code>
        </div>
      ))}
    </div>
  );
  return (
    <div className="file">
      <div className="filehead">
        <button onClick={() => set(!open)}>
          {open ? <ChevronDown /> : <ChevronRight />}
          <FileCode2 />
          {file.path}
        </button>
        <b className="green">
          +{lines.filter((l) => l.kind === "plus").length}
        </b>
        <b className="red">−{lines.filter((l) => l.kind === "minus").length}</b>
        <CopyButton label="Copy proposed file" text={file.after} />
      </div>
      {open &&
        (split ? (
          <div className="split">
            {render("left")}
            {render("right")}
          </div>
        ) : (
          render("all")
        ))}
    </div>
  );
}
export function Timeline({
  steps,
  select,
}: {
  steps: Step[];
  select?: (id: string) => void;
}) {
  return (
    <div className="timeline">
      {steps.map((s, i) => {
        const a = agents.find((x) => x.id === s.agent);
        if (!a) return null;
        return (
          <button
            key={i}
            disabled={!select}
            style={{ "--tone": a.color } as CSSProperties}
            onClick={() => select?.(s.agent)}
          >
            <a.icon />
            <b>{a.label}</b>
            {s.outcome === "repair" ? (
              <span className="amber">Repair</span>
            ) : s.outcome === "error" ? (
              <span className="red">Error</span>
            ) : (
              <Check className="green" />
            )}
            <small>
              {s.ms != null
                ? time(s.ms)
                : s.recorded_at
                  ? new Date(s.recorded_at).toLocaleTimeString()
                  : ""}
            </small>
          </button>
        );
      })}
    </div>
  );
}
export function RunView({
  run,
  job,
  steps,
  current,
  commit,
  loading,
  onNew,
  stop,
}: {
  run?: Run;
  job: Job;
  steps: Step[];
  current: string;
  commit: string;
  loading: boolean;
  onNew: () => void;
  stop: () => void;
}) {
  const [tab, setTab] = useState("Changes"),
    [split, setSplit] = useState(false),
    [panel, show] = useState(""),
    [activity, setActivity] = useState(false);
  const [expand, setExpand] = useState(false);
  const selected = agents.find((a) => a.id === panel);
  const tabs = [
    ["Changes", GitCompareArrows, run?.changes.length],
    ["Evidence", BookOpen, run?.evidence?.length],
    ["Tests", FlaskConical, run?.tests?.cases?.length],
  ] as const;
  const source =
    job.source === "demo"
      ? "session-service"
      : job.source === "local"
        ? "Local repository"
        : job.url.replace("https://github.com/", "");
  const exportData = () => {
    if (!run) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(run, null, 2)], { type: "application/json" }),
    );
    a.download = "repopilot-" + run.id.slice(0, 8) + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 500);
  };
  const content = (
    <>
      <div className="tabs">
        {tabs.map(([name, Icon, n]) => (
          <button
            className={tab === name ? "selected" : ""}
            onClick={() => setTab(name)}
            key={name}
          >
            <Icon />
            {name}
            {!!n && <small>{n}</small>}
          </button>
        ))}
        <div className="spacer" />
        {tab === "Changes" && !!run?.changes.length && (
          <button
            className="icon splitToggle"
            aria-label="Toggle split diff"
            title={split ? "Unified view" : "Split view"}
            onClick={() => setSplit(!split)}
          >
            {split ? <Rows3 /> : <ArrowLeftRight />}
          </button>
        )}
        <button
          className="icon"
          aria-label="Expand panel"
          onClick={() => setExpand(!expand)}
        >
          {expand ? <Minimize2 /> : <Maximize2 />}
        </button>
      </div>
      {loading ? (
        <div className="empty">
          <LoaderCircle className="spin" />
          Waiting for the workflow…
        </div>
      ) : (
        run && (
          <div className="filelist">
            {tab === "Changes" &&
              (run.changes.length ? (
                run.changes.map((f) => (
                  <Diff key={f.path} file={f} split={split} />
                ))
              ) : run.diff ? (
                <pre>{run.diff}</pre>
              ) : (
                <div className="empty">No changes were proposed.</div>
              ))}
            {tab === "Evidence" &&
              (run.evidence?.length ? (
                run.evidence.map((e) => (
                  <div className="file" key={e.id}>
                    <div className="filehead">
                      <FileCode2 />
                      {e.file_path} · L{e.start_line}–{e.end_line}
                      <div className="spacer" />#{e.id}
                      <CopyButton text={e.content} />
                    </div>
                    <Source
                      code={e.content}
                      start={e.start_line}
                      py={e.file_path.endsWith(".py")}
                    />
                  </div>
                ))
              ) : (
                <div className="empty">No source matches.</div>
              ))}
            {tab === "Tests" && (
              <>
                <div className="testinfo">
                  {run.tests_executed
                    ? Object.entries(run.execution || {}).map(([k, v]) => (
                        <span
                          key={k}
                          className={v === "passed" ? "green" : "amber"}
                        >
                          {k} · {words(v)}
                        </span>
                      ))
                    : "Test plan only · No test call completed."}
                </div>
                {run.tests?.regression_test && (
                  <>
                    <div className="filehead">
                      <FlaskConical />
                      Regression test
                      <div className="spacer" />
                      <CopyButton text={run.tests.regression_test} />
                    </div>
                    <Source code={run.tests.regression_test} />
                  </>
                )}
              </>
            )}
          </div>
        )
      )}
    </>
  );
  return (
    <>
      <div className="hero">
        <div>
          <div className="title">
            <h1>{job.issue}</h1>
            <Badge status={run?.status || "running"} />
          </div>
          <div className="meta">
            <span>
              <FolderGit2 />
              {source}
            </span>
            {run?.verification && (
              <span className={run.verification.endsWith("_passed") ? "green" : "amber"}>
                {({
                  blocked: "Verification blocked",
                  unexecuted: "Static review only · tests not run",
                  regression_passed: "Regression passed · no independent check",
                  acceptance_passed: "Regression and independent check passed",
                })[run.verification]}
              </span>
            )}
            {commit && (
              <span className="mono">
                <GitCommitHorizontal />
                {commit.slice(0, 7)}
                <CopyButton label="Copy commit" text={commit} />
              </span>
            )}
            <span>
              <Clock3 />
              {run ? time(run.duration) : "Running"}
            </span>
            {run?.usage && (
              <span className="demo">Live · {run.usage.model}</span>
            )}
            {job.source === "demo" && (
              <span className="demo">Scripted demo</span>
            )}
          </div>
        </div>
        <div className="actions">
          {loading ? (
            <button className="outline" onClick={stop}>
              <X />
              Stop
            </button>
          ) : (
            <>
              <button
                className="outline square"
                title="Export run JSON"
                aria-label="Export run JSON"
                onClick={exportData}
              >
                <Download />
              </button>
              {run?.patch && (
                <button
                  className="outline"
                  title="Download proposed edits for review"
                  onClick={() => {
                    const a = document.createElement("a");
                    a.href = URL.createObjectURL(
                      new Blob([run.patch || ""], { type: "text/plain" }),
                    );
                    a.download =
                      "repopilot-" + run.commit.slice(0, 12) + ".patch";
                    a.click();
                    setTimeout(() => URL.revokeObjectURL(a.href), 500);
                  }}
                >
                  Patch
                </button>
              )}
              <button className="outline" onClick={onNew}>
                <RotateCcw />
                Re-run
              </button>
            </>
          )}
        </div>
      </div>
      {run && (run.error || run.feedback || run.hint) && (
        <div className="notice">
          {run.error || run.feedback} {run.hint}
        </div>
      )}
      {run?.investigation && (
        <section className="invest22" aria-label="Python investigation">
          <div><strong>Python investigation</strong><span>{run.investigation.stop.replaceAll("_"," ")}</span></div>
          <p>{run.investigation.decisions} decisions · {run.finding?.citations.length ?? 0} cited of {run.evidence?.length ?? 0} excerpts · {run.investigation.bytes ?? 0} bytes</p>
          {run.investigation.citation_failures?.map(f => <p role="note" key={f.turn}>Turn {f.turn} · Citation rejected · {f.reason.replaceAll("_"," ")}</p>)}
          {run.investigation.partial && <p role="note">Partial coverage · files or relationships may be missing.</p>}
          {run.finding && <p>{run.finding.diagnosis}</p>}
          <details open><summary>Investigation steps</summary>
            <ol>{run.investigation.steps.map((s,i) =>
              <li key={i}><strong>{s.tool}</strong> · {s.check}
                <small>{[s.route,s.result,s.ids.length ? "Evidence " + s.ids.join(", ") : ""].filter(Boolean).join(" · ")}</small>
              </li>)}</ol>
          </details>
          {!!run.evidence?.length && <details><summary>Compare citations with all retrieved excerpts</summary>
            {run.evidence.map(e => <div className="quote22" key={e.id}>
              <b>{run.finding?.citations.includes(e.id) ? "Cited" : "Retrieved only"} #{e.id}</b>
              <code>{e.file_path} · {e.start_line}–{e.end_line}</code>
              {run.investigation?.spans?.filter(s => s.id === e.id).map(s => <small key={s.id}>Selected lines {s.start}–{s.end}</small>)}
              {run.investigation?.quotes?.[e.id] && <pre>{run.investigation.quotes[e.id]}</pre>}
            </div>)}
            <p>Matching quotes confirm source text. Review whether they support the conclusion.</p>
          </details>}
        </section>
      )}
      {run?.retrieval && (
        <section className="coverage">
          <strong>
            {run.retrieval.mode === "hybrid" ? "Hybrid search" : "Code search"}
          </strong>
          <span>
            {run.retrieval.indexed_files.toLocaleString()} /{" "}
            {run.retrieval.files.toLocaleString()} files ·{" "}
            {run.retrieval.chunks.toLocaleString()} chunks
          </span>
          {run.partial_index && <b>Partial index</b>}
          {!!run.retrieval.cache_hits && (
            <span>{run.retrieval.cache_hits} cached files</span>
          )}
          {!!run.retrieval.related.length && (
            <span title={run.retrieval.related.join(", ")}>
              {run.retrieval.related.length} related files
            </span>
          )}
          {!!run.resumed_stages?.length && (
            <span>{run.resumed_stages.length} stages reused</span>
          )}
        </section>
      )}
      <section className="graph">
        <header>
          <Workflow />
          <h2>Agent workflow</h2>
          <div className="spacer" />
          <span className="muted">
            <i className="dot" />
            {steps.length} steps
          </span>
          <button
            className="icon"
            aria-label="Expand workflow"
            onClick={() => show("map")}
          >
            <Maximize2 />
          </button>
        </header>
        <AgentMap steps={steps} active={current} inspect={show} />
      </section>
      <div className="columns">
        <section className="changes">{content}</section>
        <section className="summary">
          <header>
            <Activity />
            <h2>Run summary</h2>
            <div className="spacer" />
            <button
              className="icon"
              aria-label="Show full activity"
              onClick={() => show("events")}
            >
              <ArrowUpRight />
            </button>
          </header>
          <div className="stats">
            {[
              [steps.length, "Steps"],
              [run?.attempts ?? "–", "Attempts"],
              [run?.repair_history.length ?? "–", "Repairs"],
            ].map(([v, k]) => (
              <div key={k}>
                <b>{v}</b>
                <small>{k}</small>
              </div>
            ))}
          </div>
          {run ? (
            <>
              {run.usage && (
                <details className="usage">
                  <summary>
                    Model usage · {run.usage.requests}/{run.usage.limit} calls{" "}
                    <b>
                      {run.usage.estimated_usd === null
                        ? "Unpriced"
                        : "≈ $" + run.usage.estimated_usd.toFixed(6)}
                    </b>
                  </summary>
                  <p>
                    {run.usage.input_tokens.toLocaleString()} in ·{" "}
                    {run.usage.output_tokens.toLocaleString()} out ·{" "}
                    {run.usage.cached_tokens.toLocaleString()} cached
                  </p>
                  {run.usage.calls.map((c, i) => (
                    <div key={i}>
                      <span>{c.stage}</span>
                      <span>
                        {c.status} {c.http_status} · {time(c.latency_ms)}
                      </span>
                    </div>
                  ))}
                  <small>
                    {run.usage.missing_usage
                      ? "Some requests did not return usage."
                      : "Standard rate estimate. Check billing for actual charges."}
                  </small>
                </details>
              )}
              <div className="insight">
                {!!run.memory?.length && (
                  <>
                    <h3>
                      <BookOpen />
                      Memory recalled
                    </h3>
                    <p>
                      {[...new Set(run.memory.flatMap((m) => m.paths))].join(
                        ", ",
                      )}
                    </p>
                  </>
                )}
                <h3>
                  <ScanSearch />
                  Diagnosis
                </h3>
                <p>{run.finding?.diagnosis || "No supported diagnosis."}</p>
                <h3>
                  <ShieldCheck />
                  Review
                </h3>
                <p>{run.review?.feedback || "Review has not completed."}</p>
              </div>
              <button className="toggle" onClick={() => setActivity(!activity)}>
                <History />
                Agent activity
                <div className="spacer" />
                {activity ? <ChevronDown /> : <ChevronRight />}
              </button>
            </>
          ) : null}
          {(activity || loading) && <Timeline steps={steps} select={show} />}
        </section>
      </div>
      {expand && (
        <Dialog title="Run files" wide close={() => setExpand(false)}>
          {content}
        </Dialog>
      )}
      {panel && (
        <Dialog
          wide={panel === "map"}
          title={
            selected
              ? selected.label + " agent"
              : panel === "map"
                ? "Agent workflow"
                : "Agent activity"
          }
          close={() => show("")}
        >
          {panel === "map" ? (
            <AgentMap steps={steps} active={current} inspect={show} big />
          ) : panel === "events" ? (
            <Timeline steps={steps} select={show} />
          ) : (
            selected && (
              <>
                <p>{selected.role}</p>
                <Timeline steps={steps.filter((s) => s.agent === panel)} />
                {panel === "planner" &&
                  run?.plan?.steps.map((s) => <p key={s}>{s}</p>)}
                {panel === "repository" &&
                  run?.evidence?.map((e) => (
                    <p key={e.id}>
                      {e.file_path} · lines {e.start_line}–{e.end_line}
                    </p>
                  ))}
                <p>
                  {panel === "investigator"
                    ? run?.finding?.diagnosis
                    : panel === "solution"
                      ? run?.proposal?.rationale
                      : panel === "reviewer"
                        ? run?.review?.feedback
                        : panel === "testing"
                          ? run?.tests?.cases?.join(" · ")
                          : ""}
                </p>
                {run?.repair_history
                  .filter((h) => h.agent === panel)
                  .map((h) => (
                    <pre key={h.attempt}>
                      Attempt {h.attempt} · {h.reason}
                    </pre>
                  ))}
                <button className="outline" onClick={() => show("events")}>
                  All steps
                  <ChevronRight />
                </button>
              </>
            )
          )}
        </Dialog>
      )}
    </>
  );
}
