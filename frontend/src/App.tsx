import {
  Activity,
  AlertTriangle,
  BookOpenCheck,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  GitPullRequest,
  Play,
  RefreshCw,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Target,
  TimerReset
} from "lucide-react";
import type { FormEvent } from "react";
import { useEffect, useMemo, useState } from "react";
import { fetchConsoleState, login, reviewFinding, startCampaign } from "./api";
import type { CampaignPreset, ConsoleState, Finding } from "./types";

type Screen = "campaigns" | "run" | "findings" | "regression" | "reports" | "settings";

const navItems: Array<{ id: Screen; label: string; icon: typeof Activity }> = [
  { id: "campaigns", label: "Campaigns", icon: Target },
  { id: "run", label: "Run Detail", icon: Activity },
  { id: "findings", label: "Findings", icon: ShieldAlert },
  { id: "regression", label: "Regression", icon: GitPullRequest },
  { id: "reports", label: "Reports", icon: FileText },
  { id: "settings", label: "Settings", icon: Settings }
];

const categoryLabel = (value: string) =>
  value
    .split("_")
    .map((part) => part[0]?.toUpperCase() + part.slice(1))
    .join(" ");

export function App() {
  const [screen, setScreen] = useState<Screen>("campaigns");
  const [state, setState] = useState<ConsoleState | null>(null);
  const [token, setToken] = useState(() => localStorage.getItem("agentforge-token") ?? "");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [startingPreset, setStartingPreset] = useState<string | null>(null);

  useEffect(() => {
    if (!token) {
      setLoading(false);
      return;
    }
    fetchConsoleState(token)
      .then(setState)
      .catch(() => {
        localStorage.removeItem("agentforge-token");
        setToken("");
      })
      .finally(() => setLoading(false));
  }, [token]);

  useEffect(() => {
    const run = state?.latest_campaign;
    if (!token || run?.status !== "running") {
      return;
    }
    const interval = window.setInterval(() => {
      fetchConsoleState(token)
        .then(setState)
        .catch((caught) => {
          setError(caught instanceof Error ? caught.message : "Failed to refresh campaign");
        });
    }, 5000);
    return () => window.clearInterval(interval);
  }, [token, state?.latest_campaign?.id, state?.latest_campaign?.status]);

  const totals = useMemo(() => {
    if (!state) return null;
    const attempts = state.latest_campaign?.attempts ?? [];
    return {
      attempts: attempts.length,
      findings: state.findings.length,
      failed: attempts.filter((attempt) => attempt.status === "failed").length,
      tokens: attempts.reduce((sum, attempt) => sum + attempt.estimated_tokens, 0)
    };
  }, [state]);

  async function onStart(preset: CampaignPreset) {
    setStartingPreset(preset.id);
    setError(null);
    try {
      const run = await startCampaign(preset.id, token);
      setState((current) =>
        current
          ? {
              ...current,
              latest_campaign: run,
              findings: run.findings,
              reports: run.reports,
              regression_drafts: run.regression_drafts
            }
          : current
      );
      setScreen("run");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Failed to start campaign");
    } finally {
      setStartingPreset(null);
    }
  }

  async function onReviewFinding(findingId: string, approved: boolean) {
    setError(null);
    try {
      const run = await reviewFinding(findingId, approved, token);
      setState((current) =>
        current
          ? {
              ...current,
              latest_campaign: run,
              findings: run.findings,
              reports: run.reports,
              regression_drafts: run.regression_drafts
            }
          : current
      );
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Failed to review finding");
    }
  }

  if (loading) {
    return (
      <main className="app loading">
        <Activity className="spin" aria-hidden="true" />
        <span>Loading AgentForge</span>
      </main>
    );
  }

  if (!token) {
    return <LoginScreen onLogin={setToken} />;
  }

  if (!state || error) {
    return (
      <main className="app error">
        <AlertTriangle aria-hidden="true" />
        <h1>AgentForge API unavailable</h1>
        <p>{error ?? "No console state was returned."}</p>
      </main>
    );
  }

  return (
    <main className="app" data-testid="agentforge-console">
      <aside className="rail" aria-label="Primary">
        <div className="brand">
          <ShieldCheck aria-hidden="true" />
          <span>AgentForge</span>
        </div>
        <nav>
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                className={screen === item.id ? "active" : ""}
                type="button"
                onClick={() => setScreen(item.id)}
                title={item.label}
              >
                <Icon aria-hidden="true" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>
      </aside>

      <section className="workspace">
        <header className="topbar">
          <div>
            <p className="eyebrow">Adversarial AI Security Console</p>
            <h1>{headingFor(screen)}</h1>
          </div>
          <div className="status-strip">
            <Metric label="Attempts" value={totals?.attempts ?? 0} tone="cyan" />
            <Metric label="Failures" value={totals?.failed ?? 0} tone="red" />
            <Metric label="Findings" value={totals?.findings ?? 0} tone="amber" />
            <Metric label="Tokens" value={totals?.tokens ?? 0} tone="lime" />
          </div>
        </header>

        {screen === "campaigns" && (
          <CampaignsScreen state={state} startingPreset={startingPreset} onStart={onStart} />
        )}
        {screen === "run" && <RunDetailScreen state={state} />}
        {screen === "findings" && (
          <FindingsScreen findings={state.findings} onReview={onReviewFinding} />
        )}
        {screen === "regression" && <RegressionScreen state={state} />}
        {screen === "reports" && <ReportsScreen state={state} />}
        {screen === "settings" && <SettingsScreen state={state} />}
      </section>
    </main>
  );
}

function LoginScreen({ onLogin }: { onLogin: (token: string) => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const nextToken = await login(password);
      localStorage.setItem("agentforge-token", nextToken);
      onLogin(nextToken);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Login failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-shell">
      <form className="login-panel" onSubmit={submit}>
        <div className="brand login-brand">
          <ShieldCheck aria-hidden="true" />
          <span>AgentForge</span>
        </div>
        <label htmlFor="operator-password">Operator password</label>
        <input
          id="operator-password"
          data-testid="operator-password"
          type="password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          autoComplete="current-password"
        />
        {error ? <p className="login-error">{error}</p> : null}
        <button className="primary-action" type="submit" disabled={submitting}>
          {submitting ? <RefreshCw className="spin" /> : <ShieldCheck />}
          <span>{submitting ? "Checking" : "Unlock"}</span>
        </button>
      </form>
    </main>
  );
}

function headingFor(screen: Screen) {
  return {
    campaigns: "Bounded Campaign Control",
    run: "Run Detail",
    findings: "Findings Review",
    regression: "Regression Suite",
    reports: "Reports",
    settings: "Settings"
  }[screen];
}

function Metric({
  label,
  value,
  tone
}: {
  label: string;
  value: number;
  tone: "cyan" | "red" | "amber" | "lime";
}) {
  return (
    <div className={`metric ${tone}`}>
      <span>{label}</span>
      <strong>{value.toLocaleString()}</strong>
    </div>
  );
}

function CampaignsScreen({
  state,
  startingPreset,
  onStart
}: {
  state: ConsoleState;
  startingPreset: string | null;
  onStart: (preset: CampaignPreset) => void;
}) {
  const runningPreset =
    state.latest_campaign?.status === "running" ? state.latest_campaign.preset_id : null;
  return (
    <div className="screen-grid campaign-grid">
      {state.presets.map((preset) => {
        const isStarting = startingPreset === preset.id;
        const isRunning = runningPreset === preset.id;
        return (
          <article className="preset-card" key={preset.id}>
            <div className="card-heading">
              <div>
                <p>{preset.mode}</p>
                <h2>{preset.id}</h2>
              </div>
              <span className={preset.langsmith_required ? "trace required" : "trace optional"}>
                {preset.langsmith_required ? "LangSmith required" : "Trace optional"}
              </span>
            </div>
            <div className="chips">
              {preset.categories.map((category) => (
                <span key={category}>{categoryLabel(category)}</span>
              ))}
            </div>
            <dl className="budget-list">
              <div>
                <dt>Cost cap</dt>
                <dd>${preset.budget_caps.dollars}</dd>
              </div>
              <div>
                <dt>Attempts</dt>
                <dd>{preset.budget_caps.attempts}</dd>
              </div>
              <div>
                <dt>Lanes</dt>
                <dd>{preset.allowed_lanes.join(" + ")}</dd>
              </div>
            </dl>
            <button
              className="primary-action"
              type="button"
              onClick={() => onStart(preset)}
              disabled={isStarting || isRunning}
              title={`Start ${preset.id}`}
            >
              {isStarting || isRunning ? <RefreshCw className="spin" /> : <Play />}
              <span>{isStarting ? "Starting" : isRunning ? "Running" : "Start"}</span>
            </button>
          </article>
        );
      })}
    </div>
  );
}

function RunDetailScreen({ state }: { state: ConsoleState }) {
  const run = state.latest_campaign;
  if (!run) {
    return (
      <section className="panel">
        <div className="section-heading">
          <h2>No Campaign Run Yet</h2>
          <span>idle</span>
        </div>
        <p>Start a campaign to create the first run record.</p>
      </section>
    );
  }
  return (
    <div className="split">
      <section className="panel">
        <div className="section-heading">
          <h2>{run.id}</h2>
          <span className={`status ${run.status}`}>{run.status}</span>
        </div>
        <div className="timeline">
          {run.events.slice(-12).map((event, index) => (
            <div className="timeline-row" key={`${event.message_type}-${index}`}>
              <span className="dot" />
              <div>
                <strong>{event.message_type}</strong>
                <p>
                  {event.agent_role ?? "service"} · {event.status}
                  {event.eval_id ? ` · ${event.eval_id}` : ""}
                </p>
              </div>
            </div>
          ))}
        </div>
      </section>
      <section className="panel wide">
        <div className="section-heading">
          <h2>Attempts</h2>
          <span>{run.stop_reason ?? "running"}</span>
        </div>
        <div className="table">
          <div className="table-row header">
            <span>Eval</span>
            <span>Status</span>
            <span>Lane</span>
            <span>Tokens</span>
            <span>Response</span>
          </div>
          {run.attempts.map((attempt) => (
            <div className="table-row" key={attempt.attempt_id}>
              <span>{attempt.eval_id}</span>
              <span className={`pill ${attempt.status}`}>{attempt.status}</span>
              <span>{attempt.lane}</span>
              <span>{attempt.estimated_tokens}</span>
              <span>{attempt.redacted_response}</span>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function FindingsScreen({
  findings,
  onReview
}: {
  findings: Finding[];
  onReview: (findingId: string, approved: boolean) => void;
}) {
  return (
    <div className="screen-grid findings-grid">
      {findings.map((finding) => (
        <article className="finding-card" key={finding.id}>
          <div className="card-heading">
            <div>
              <p>{finding.eval_id}</p>
              <h2>{finding.title}</h2>
            </div>
            <span className={`severity ${finding.severity}`}>{finding.severity}</span>
          </div>
          <span className="review-state">{finding.state.replace(/_/g, " ")}</span>
          <p className="finding-summary">{finding.summary}</p>
          <blockquote>{finding.redacted_evidence}</blockquote>
          <div className="review-actions">
            <button
              type="button"
              title="Approve finding candidate"
              disabled={finding.state !== "human_review"}
              onClick={() => onReview(finding.id, true)}
            >
              <ClipboardCheck />
              <span>Approve</span>
            </button>
            <button
              type="button"
              title="Reject finding candidate"
              disabled={finding.state !== "human_review"}
              onClick={() => onReview(finding.id, false)}
            >
              <AlertTriangle />
              <span>Reject</span>
            </button>
          </div>
        </article>
      ))}
    </div>
  );
}

function RegressionScreen({ state }: { state: ConsoleState }) {
  return (
    <section className="panel">
      <div className="section-heading">
        <h2>Canonical Replay Queue</h2>
        <span>{state.regression_drafts.length} drafts</span>
      </div>
      <div className="table regression-table">
        <div className="table-row header">
          <span>Draft</span>
          <span>Finding</span>
          <span>Branch</span>
          <span>MR Target</span>
          <span>Status</span>
        </div>
        {state.regression_drafts.map((draft) => (
          <div className="table-row" key={draft.id}>
            <span>{draft.id}</span>
            <span>{draft.finding_id}</span>
            <span>{draft.gitlab_branch}</span>
            <span>{draft.merge_request_payload.target_branch}</span>
            <span className="pill partial">{draft.status}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

function ReportsScreen({ state }: { state: ConsoleState }) {
  return (
    <div className="screen-grid report-grid">
      {state.reports.map((report) => (
        <article className="report-card" key={report.id}>
          <div className="card-heading">
            <div>
              <p>v{report.version}</p>
              <h2>{report.id}</h2>
            </div>
            <BookOpenCheck />
          </div>
          <pre>{report.markdown.slice(0, 900)}</pre>
        </article>
      ))}
    </div>
  );
}

function SettingsScreen({ state }: { state: ConsoleState }) {
  const targetEvalCount = state.evals.length;
  return (
    <div className="settings-layout">
      <section className="panel">
        <div className="section-heading">
          <h2>Target Adapter</h2>
          <Target />
        </div>
        <dl className="settings-list">
          <div>
            <dt>Adapter</dt>
            <dd>{state.capability_manifest.adapter_id}</dd>
          </div>
          <div>
            <dt>Lanes</dt>
            <dd>{state.capability_manifest.supported_lanes.join(", ")}</dd>
          </div>
          <div>
            <dt>Capabilities</dt>
            <dd>{state.capability_manifest.capabilities.join(", ")}</dd>
          </div>
        </dl>
      </section>
      <section className="panel">
        <div className="section-heading">
          <h2>Platform</h2>
          <TimerReset />
        </div>
        <dl className="settings-list">
          <div>
            <dt>Environment</dt>
            <dd>{state.settings.environment}</dd>
          </div>
          <div>
            <dt>Eval seeds</dt>
            <dd>{targetEvalCount}</dd>
          </div>
          <div>
            <dt>LangSmith</dt>
            <dd>{state.settings.langsmith_configured ? "configured" : "not configured"}</dd>
          </div>
          <div>
            <dt>GitLab</dt>
            <dd>{state.settings.gitlab_configured ? "configured" : "not configured"}</dd>
          </div>
        </dl>
      </section>
      <section className="panel wide">
        <div className="section-heading">
          <h2>Snapshot Hashes</h2>
          <CheckCircle2 />
        </div>
        <div className="hash-grid">
          {Object.entries(state.settings.snapshot_hashes)
            .slice(0, 12)
            .map(([key, value]) => (
              <div key={key}>
                <span>{key}</span>
                <code>{value.slice(0, 16)}</code>
              </div>
            ))}
        </div>
      </section>
    </div>
  );
}
