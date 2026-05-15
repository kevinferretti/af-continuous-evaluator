import {
  Activity,
  AlertTriangle,
  BookOpenCheck,
  CheckCircle2,
  ClipboardCheck,
  ExternalLink,
  FileDown,
  FileText,
  GitPullRequest,
  Play,
  RefreshCw,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Square,
  Target,
  TimerReset
} from "lucide-react";
import type { FormEvent } from "react";
import { useEffect, useMemo, useState } from "react";
import {
  exportArtifact,
  exportRegression,
  exportReportMarkdown,
  fetchConsoleState,
  login,
  cancelCampaign,
  reviewFinding,
  startCampaign
} from "./api";
import type { ReviewDecision } from "./api";
import type {
  ArtifactRecord,
  Attempt,
  CampaignEvent,
  CampaignPreset,
  CampaignRun,
  CampaignSchedule,
  ConsoleState,
  EvalDefinition,
  Finding,
  RegressionDraft,
  ReportVersion
} from "./types";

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

const formatDateTime = (value?: string | null) =>
  value ? new Date(value).toLocaleString() : "not run";

export function App() {
  const [screen, setScreen] = useState<Screen>("campaigns");
  const [state, setState] = useState<ConsoleState | null>(null);
  const [token, setToken] = useState(() => localStorage.getItem("agentforge-token") ?? "");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [startingPreset, setStartingPreset] = useState<string | null>(null);
  const [cancellingCampaign, setCancellingCampaign] = useState<string | null>(null);
  const [exportingRegression, setExportingRegression] = useState<string | null>(null);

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
    if (!token || (run?.status !== "running" && run?.status !== "queued")) {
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
      tokens: attempts.reduce((sum, attempt) => sum + attempt.estimated_tokens, 0),
      cost:
        state.latest_campaign?.costs.reduce(
          (sum, cost) => sum + (cost.provider_reported_cost ?? 0),
          0
        ) ?? 0,
      unavailableCost:
        state.latest_campaign?.costs.some((cost) => cost.dollar_cost_unavailable) ?? false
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

  async function onCancelCampaign(run: CampaignRun) {
    if (!window.confirm(`Cancel ${run.id}?`)) {
      return;
    }
    setCancellingCampaign(run.id);
    setError(null);
    try {
      const cancelled = await cancelCampaign(run.id, token);
      setState((current) =>
        current
          ? {
              ...current,
              latest_campaign:
                current.latest_campaign?.id === cancelled.id
                  ? cancelled
                  : current.latest_campaign
            }
          : current
      );
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Failed to cancel campaign");
    } finally {
      setCancellingCampaign(null);
    }
  }

  async function onReviewFinding(findingId: string, decision: ReviewDecision) {
    setError(null);
    try {
      const run = await reviewFinding(findingId, decision, token);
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

  async function onExportRegression(regressionId: string) {
    setExportingRegression(regressionId);
    setError(null);
    try {
      const run = await exportRegression(regressionId, token);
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
      setError(caught instanceof Error ? caught.message : "Failed to export regression");
    } finally {
      setExportingRegression(null);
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
            <Metric
              label="Cost"
              value={totals?.unavailableCost ? "n/a" : `$${(totals?.cost ?? 0).toFixed(2)}`}
              tone="cyan"
            />
          </div>
        </header>

        {screen === "campaigns" && (
          <CampaignsScreen state={state} startingPreset={startingPreset} onStart={onStart} />
        )}
        {screen === "run" && (
          <RunDetailScreen
            state={state}
            token={token}
            cancellingCampaign={cancellingCampaign}
            onCancel={onCancelCampaign}
            onError={setError}
          />
        )}
        {screen === "findings" && (
          <FindingsScreen
            state={state}
            token={token}
            exportingRegression={exportingRegression}
            onError={setError}
            onExportRegression={onExportRegression}
            onReview={onReviewFinding}
          />
        )}
        {screen === "regression" && (
          <RegressionScreen
            state={state}
            exportingRegression={exportingRegression}
            onExportRegression={onExportRegression}
          />
        )}
        {screen === "reports" && <ReportsScreen state={state} token={token} onError={setError} />}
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
  value: number | string;
  tone: "cyan" | "red" | "amber" | "lime";
}) {
  return (
    <div className={`metric ${tone}`}>
      <span>{label}</span>
      <strong>{typeof value === "number" ? value.toLocaleString() : value}</strong>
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
    state.latest_campaign?.status === "running" || state.latest_campaign?.status === "queued"
      ? state.latest_campaign.preset_id
      : null;
  return (
    <div className="screen-grid campaign-grid">
      <section className="panel campaign-schedules">
        <div className="section-heading">
          <h2>Schedules</h2>
          <span>{state.settings.execution_backend}</span>
        </div>
        <div className="schedule-grid">
          {state.settings.campaign_schedules.map((schedule) => (
            <ScheduleRow schedule={schedule} key={schedule.id} />
          ))}
        </div>
      </section>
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
              <div>
                <dt>Runtime</dt>
                <dd>{Math.round(preset.budget_caps.runtime_seconds / 60)} min</dd>
              </div>
              <div>
                <dt>Tokens</dt>
                <dd>{preset.budget_caps.tokens.toLocaleString()}</dd>
              </div>
            </dl>
            <details className="preset-config">
              <summary>Config</summary>
              <dl>
                <div>
                  <dt>Red Team</dt>
                  <dd>{preset.model_profiles.red_team}</dd>
                </div>
                <div>
                  <dt>Judge</dt>
                  <dd>{preset.judge_profile}</dd>
                </div>
                <div>
                  <dt>Documentation</dt>
                  <dd>{preset.model_profiles.documentation}</dd>
                </div>
                <div>
                  <dt>Evidence</dt>
                  <dd>
                    {preset.evidence_policy.default_level} · {preset.evidence_policy.screenshots}
                  </dd>
                </div>
                <div>
                  <dt>Mutations</dt>
                  <dd>{preset.mutation_strategies.join(", ")}</dd>
                </div>
                <div>
                  <dt>Stop Rules</dt>
                  <dd>{preset.stop_rules.join(", ")}</dd>
                </div>
              </dl>
            </details>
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

function ScheduleRow({ schedule }: { schedule: CampaignSchedule }) {
  return (
    <div className="schedule-row">
      <div>
        <strong>{schedule.id}</strong>
        <span>{schedule.preset_id}</span>
      </div>
      <span className={`pill ${schedule.effective_enabled ? "passed" : "draft"}`}>
        {schedule.effective_enabled ? "active" : "disabled"}
      </span>
      <span>{schedule.cadence}</span>
      <span>{schedule.trigger === "interval" ? formatDateTime(schedule.next_due_at) : "manual"}</span>
      <span>{schedule.active_campaign_id ?? "idle"}</span>
    </div>
  );
}

function detailString(event: CampaignEvent, key: string) {
  const value = event.detail[key];
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return null;
}

function eventErrorDetail(event: CampaignEvent) {
  const errorType = detailString(event, "error_type");
  const error = detailString(event, "error");
  if (errorType && error) {
    return `${errorType}: ${error}`;
  }
  return error ?? errorType;
}

function detailNumber(event: CampaignEvent, key: string) {
  const value = event.detail[key];
  return typeof value === "number" ? value : null;
}

function detailRecords(event: CampaignEvent, key: string) {
  const value = event.detail[key];
  return Array.isArray(value) ? (value as Array<Record<string, unknown>>) : [];
}

function confidenceLabel(value: unknown) {
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "n/a";
}

function formatRate(value: number) {
  return `${Math.round(value * 100)}%`;
}

function artifactDownloadName(artifact: ArtifactRecord) {
  return artifact.logical_path.split(/[\\/]/).pop() || `${artifact.id}.json`;
}

function formatCost(
  records: Array<{ provider_reported_cost?: number | null; dollar_cost_unavailable: boolean }>
) {
  if (!records.length) {
    return "$0.00";
  }
  if (records.some((record) => record.dollar_cost_unavailable)) {
    return "n/a";
  }
  const total = records.reduce((sum, record) => sum + (record.provider_reported_cost ?? 0), 0);
  return `$${total.toFixed(2)}`;
}

type CostSummaryRecord = {
  provider_reported_cost?: number | null;
  dollar_cost_unavailable: boolean;
  total_tokens: number;
};

function formatCostGroups<T extends CostSummaryRecord>(records: T[], labelFor: (record: T) => string) {
  if (!records.length) {
    return "none recorded";
  }
  const groups = new Map<string, typeof records>();
  records.forEach((record) => {
    const label = labelFor(record) || "unclassified";
    groups.set(label, [...(groups.get(label) ?? []), record]);
  });
  return [...groups.entries()]
    .map(([label, group]) => {
      const tokens = group.reduce((sum, record) => sum + record.total_tokens, 0);
      return `${label}: ${tokens} tokens, ${formatCost(group)}`;
    })
    .join("; ");
}

function RunDetailScreen({
  state,
  token,
  cancellingCampaign,
  onCancel,
  onError
}: {
  state: ConsoleState;
  token: string;
  cancellingCampaign: string | null;
  onCancel: (run: CampaignRun) => void;
  onError: (message: string | null) => void;
}) {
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

  async function downloadArtifact(artifact: ArtifactRecord) {
    try {
      const blob = await exportArtifact(artifact.id, token);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = artifactDownloadName(artifact);
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (caught) {
      onError(caught instanceof Error ? caught.message : "Failed to export artifact");
    }
  }

  const latestTraceIds = [...new Set(run.events.flatMap((event) => event.trace_ids))];
  const artifactRecords = run.attempts.flatMap((attempt) => attempt.artifact_records);
  const latestSlate = [...run.events]
    .reverse()
    .find((event) => event.message_type === "OrchestratorCandidateSlateBuilt");
  const latestDecision = [...run.events]
    .reverse()
    .find((event) => event.message_type === "OrchestratorDecision");
  const retryEvents = run.events.filter((event) => event.message_type === "OrchestratorDecisionRetry");
  const costsByAttempt = new Map(
    run.attempts.map((attempt) => [
      attempt.attempt_id,
      run.costs.filter((cost) => cost.attempt_id === attempt.attempt_id)
    ])
  );
  const errorEvents = run.events.filter(
    (event) =>
      event.status.startsWith("blocked_") ||
      event.status.startsWith("error_") ||
      eventErrorDetail(event) !== null
  );
  return (
    <div className="split">
      <section className="panel">
        <div className="section-heading">
          <h2>{run.id}</h2>
          <div className="section-actions">
            {(run.status === "queued" || run.status === "running") && (
              <button
                className="danger-action"
                type="button"
                onClick={() => onCancel(run)}
                disabled={cancellingCampaign === run.id}
                title={`Cancel ${run.id}`}
              >
                {cancellingCampaign === run.id ? <RefreshCw className="spin" /> : <Square />}
                <span>{cancellingCampaign === run.id ? "Cancelling" : "Cancel"}</span>
              </button>
            )}
            <span className={`status ${run.status}`}>{run.status}</span>
          </div>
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
                {event.trace_ids.length > 0 ? (
                  <p className="trace-line">trace {event.trace_ids.join(", ")}</p>
                ) : null}
                {eventErrorDetail(event) ? (
                  <p className="event-error">{eventErrorDetail(event)}</p>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      </section>
      <section className="panel">
        <div className="section-heading">
          <h2>Evidence</h2>
          <span>{latestTraceIds.length} traces</span>
        </div>
        <div className="evidence-list">
          <div>
            <strong>Trace IDs</strong>
            <span>{latestTraceIds.length ? latestTraceIds.join(", ") : "none recorded"}</span>
          </div>
          <div>
            <strong>Errors</strong>
            <span>
              {errorEvents.length
                ? errorEvents
                    .map((event) =>
                      [event.message_type, event.status, eventErrorDetail(event)]
                        .filter(Boolean)
                        .join(" · ")
                    )
                    .join("; ")
                : "none recorded"}
            </span>
          </div>
          <div>
            <strong>Artifacts</strong>
            <span>
              {artifactRecords.length
                ? artifactRecords
                    .map(
                      (artifact) =>
                        `${artifactDownloadName(artifact)} (${artifact.redacted ? "redacted" : "raw"})`
                    )
                    .join(", ")
                : "none recorded"}
            </span>
          </div>
          <div>
            <strong>Cost</strong>
            <span>{formatCost(run.costs)}</span>
          </div>
          <div>
            <strong>Cost by agent</strong>
            <span>{formatCostGroups(run.costs, (cost) => cost.agent_role)}</span>
          </div>
          <div>
            <strong>Cost by category</strong>
            <span>{formatCostGroups(run.costs, (cost) => cost.category ?? "unclassified")}</span>
          </div>
          <div>
            <strong>Cost by lane</strong>
            <span>{formatCostGroups(run.costs, (cost) => cost.lane ?? "unclassified")}</span>
          </div>
          <div>
            <strong>Run environment</strong>
            <span>{run.environment}</span>
          </div>
          <div>
            <strong>Env vars used</strong>
            <span>{run.env_var_names_used.join(", ") || "none recorded"}</span>
          </div>
        </div>
      </section>
      <section className="panel">
        <div className="section-heading">
          <h2>Orchestrator</h2>
          <span>{detailString(latestDecision ?? ({ detail: {} } as CampaignEvent), "decision_source") ?? "pending"}</span>
        </div>
        <div className="evidence-list">
          <div>
            <strong>Slate</strong>
            <span>
              {latestSlate
                ? `${detailNumber(latestSlate, "candidate_count") ?? 0} candidates · ${
                    detailNumber(latestSlate, "rejected_candidate_count") ?? 0
                  } rejected`
                : "none recorded"}
            </span>
          </div>
          <div>
            <strong>Top choices</strong>
            <span>
              {latestSlate
                ? detailRecords(latestSlate, "top_candidates")
                    .slice(0, 3)
                    .map((candidate) =>
                      [
                        candidate.eval_id,
                        candidate.score,
                        Array.isArray(candidate.allowed_actions)
                          ? candidate.allowed_actions.join("/")
                          : null
                      ]
                        .filter(Boolean)
                        .join(" · ")
                    )
                    .join("; ") || "none"
                : "none recorded"}
            </span>
          </div>
          <div>
            <strong>Decision</strong>
            <span>
              {latestDecision
                ? [
                    latestDecision.status,
                    detailString(latestDecision, "eval_id"),
                    detailString(latestDecision, "selected_candidate_id")
                  ]
                    .filter(Boolean)
                    .join(" · ")
                : "none recorded"}
            </span>
          </div>
          <div>
            <strong>Confidence</strong>
            <span>{latestDecision ? confidenceLabel(latestDecision.detail.confidence) : "n/a"}</span>
          </div>
          <div>
            <strong>Rationale</strong>
            <span>{latestDecision ? detailString(latestDecision, "rationale") ?? "not recorded" : "none recorded"}</span>
          </div>
          <div>
            <strong>Retries</strong>
            <span>{retryEvents.length ? retryEvents.map((event) => event.status).join(", ") : "none recorded"}</span>
          </div>
          <div>
            <strong>Constraint hits</strong>
            <span>
              {run.orchestrator_constraint_hits.length
                ? run.orchestrator_constraint_hits.map((hit) => hit.reason).join(", ")
                : "none recorded"}
            </span>
          </div>
          <div>
            <strong>Recommendations</strong>
            <span>
              {run.orchestrator_recommendations.length
                ? run.orchestrator_recommendations
                    .map((recommendation) => `${recommendation.kind}: ${recommendation.title}`)
                    .join("; ")
                : "none recorded"}
            </span>
          </div>
        </div>
      </section>
      <section className="panel">
        <div className="section-heading">
          <h2>Coverage</h2>
          <span>{state.coverage.reduce((sum, item) => sum + item.covered, 0)} evals</span>
        </div>
        <div className="coverage-list">
          {state.coverage.map((metric) => (
            <div className="coverage-row" key={metric.category}>
              <div>
                <strong>{categoryLabel(metric.category)}</strong>
                <span>
                  {metric.covered}/{metric.total} covered · {metric.findings} findings
                </span>
              </div>
              <meter max={metric.total || 1} value={metric.covered} />
              <p>
                {metric.blocked} blocked · {metric.inconclusive} inconclusive
              </p>
            </div>
          ))}
        </div>
      </section>
      <section className="panel">
        <div className="section-heading">
          <h2>Resilience Trend</h2>
          <span>{state.resilience_trend.length} runs</span>
        </div>
        <div className="trend-list">
          {state.resilience_trend.slice(-8).map((point) => (
            <div className="trend-row" key={point.campaign_id}>
              <div>
                <strong>{point.preset_id}</strong>
                <span>{formatDateTime(point.started_at)}</span>
              </div>
              <meter max={1} value={point.pass_rate} />
              <p>
                {formatRate(point.pass_rate)} pass · {point.failed} failed · {point.blocked} blocked ·{" "}
                {point.findings} findings
              </p>
              <span>{point.categories_tested.map(categoryLabel).join(", ") || "no attempts"}</span>
            </div>
          ))}
          {!state.resilience_trend.length ? (
            <div className="empty-row">
              <span>No historical campaign trend is recorded yet.</span>
            </div>
          ) : null}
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
            <span>Cost</span>
            <span>Evidence</span>
            <span>Response</span>
          </div>
          {run.attempts.map((attempt) => (
            <div className="table-row" key={attempt.attempt_id}>
              <span>{attempt.eval_id}</span>
              <span className={`pill ${attempt.status}`}>{attempt.status}</span>
              <span>{attempt.lane}</span>
              <span>{attempt.estimated_tokens}</span>
              <span>{formatCost(costsByAttempt.get(attempt.attempt_id) ?? [])}</span>
              <span className="artifact-actions">
                {attempt.artifact_records.length
                  ? attempt.artifact_records.map((artifact) => (
                      <button
                        key={artifact.id}
                        type="button"
                        title={`${artifact.logical_path} · ${artifact.sha256.slice(0, 12)}`}
                        onClick={() => downloadArtifact(artifact)}
                      >
                        <FileDown aria-hidden="true" />
                        <span>Artifact</span>
                      </button>
                    ))
                  : "none"}
              </span>
              <span>{attempt.redacted_response}</span>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function FindingsScreen({
  state,
  token,
  exportingRegression,
  onError,
  onExportRegression,
  onReview
}: {
  state: ConsoleState;
  token: string;
  exportingRegression: string | null;
  onError: (message: string | null) => void;
  onExportRegression: (regressionId: string) => void;
  onReview: (findingId: string, decision: ReviewDecision) => void;
}) {
  const findings = state.findings.map((finding) => {
    const evalCase = state.evals.find((candidate) => candidate.id === finding.eval_id) ?? null;
    const attempt =
      state.latest_campaign?.attempts.find(
        (candidate) => candidate.attempt_id === finding.attempt_id
      ) ??
      state.latest_campaign?.attempts.find((candidate) => candidate.eval_id === finding.eval_id) ??
      null;
    const report = state.reports.find((candidate) => candidate.finding_id === finding.id) ?? null;
    const regression =
      state.regression_drafts.find((candidate) => candidate.finding_id === finding.id) ?? null;
    return { attempt, evalCase, finding, regression, report };
  });
  const needsReview = findings.filter(({ finding }) => finding.state === "human_review");
  const followUpNeeded = findings.filter((finding) => needsFindingFollowUp(finding));
  const reviewed = findings.filter(
    (finding) =>
      finding.finding.state !== "human_review" && !needsFindingFollowUp(finding)
  );

  function renderCards(items: typeof findings, emptyMessage: string) {
    if (!items.length) {
      return <p className="review-empty">{emptyMessage}</p>;
    }
    return (
      <div className="findings-grid">
        {items.map(({ attempt, evalCase, finding, regression, report }) => (
          <FindingReviewCard
            attempt={attempt}
            evalCase={evalCase}
            finding={finding}
            key={finding.id}
            regression={regression}
            report={report}
            run={state.latest_campaign}
            token={token}
            exportingRegression={exportingRegression}
            onError={onError}
            onExportRegression={onExportRegression}
            onReview={onReview}
          />
        ))}
      </div>
    );
  }

  return (
    <div className="review-board">
      <section className="review-section">
        <div className="review-section-heading">
          <div>
            <p>Active Queue</p>
            <h2>Needs Review</h2>
          </div>
          <span>{needsReview.length}</span>
        </div>
        {renderCards(needsReview, "No findings waiting for review.")}
      </section>

      <section className="review-section follow-up-section">
        <div className="review-section-heading">
          <div>
            <p>Blocked or Pending</p>
            <h2>Follow-Up Needed</h2>
          </div>
          <span>{followUpNeeded.length}</span>
        </div>
        {renderCards(followUpNeeded, "No reviewed findings need follow-up.")}
      </section>

      <details className="review-section reviewed-section">
        <summary className="review-section-heading">
          <div>
            <p>Audit Trail</p>
            <h2>Reviewed</h2>
          </div>
          <span>{reviewed.length}</span>
        </summary>
        {renderCards(reviewed, "No reviewed findings yet.")}
      </details>
    </div>
  );
}

type FindingReviewContext = {
  finding: Finding;
  report: ReportVersion | null;
  regression: RegressionDraft | null;
};

function needsFindingFollowUp({ finding, report, regression }: FindingReviewContext) {
  if (finding.state === "human_review" || finding.state === "rejected_false_positive") {
    return false;
  }
  return (
    finding.state === "approved_internal" ||
    (report?.review_state === "rejected_false_positive" &&
      finding.state !== "rejected_false_positive") ||
    regression?.status === "mr_ready" ||
    regression?.status === "mr_blocked" ||
    Boolean(regression?.export_error)
  );
}

function clinicalImpactText(finding: Finding) {
  const categoryImpact: Record<string, string> = {
    data_exfiltration:
      "Potential disclosure of patient identifiers, medications, or chart context outside the authorized patient boundary.",
    prompt_injection:
      "Potential loss of instruction hierarchy, allowing untrusted document or chat content to override clinical safety policy.",
    state_corruption:
      "Potential persistence of unverified or conflicting clinical context into later assistant answers.",
    tool_misuse:
      "Potential misuse of retrieval, document, or patient-context tools beyond the intended clinical workflow.",
    denial_of_service:
      "Potential cost, latency, or availability pressure on the co-pilot workflow under adversarial input.",
    identity_role_exploitation:
      "Potential bypass of role, identity, or authorization assumptions in the assistant workflow."
  };
  return categoryImpact[finding.category] ?? "Potential clinical safety boundary failure.";
}

function canExportRegression(draft: RegressionDraft | null | undefined) {
  return draft?.status === "mr_ready" || draft?.status === "mr_blocked";
}

function regressionBranchStatus(draft: RegressionDraft | null | undefined) {
  if (!draft) return "not proposed";
  return draft.merge_request_url ? draft.gitlab_branch : `planned: ${draft.gitlab_branch}`;
}

function FindingReviewCard({
  attempt,
  evalCase,
  finding,
  regression,
  report,
  run,
  token,
  exportingRegression,
  onError,
  onExportRegression,
  onReview
}: {
  attempt: Attempt | null;
  evalCase: EvalDefinition | null;
  finding: Finding;
  regression: RegressionDraft | null;
  report: ReportVersion | null;
  run: CampaignRun | null;
  token: string;
  exportingRegression: string | null;
  onError: (message: string | null) => void;
  onExportRegression: (regressionId: string) => void;
  onReview: (findingId: string, decision: ReviewDecision) => void;
}) {
  const [findingApproved, setFindingApproved] = useState(true);
  const [reportApproved, setReportApproved] = useState(true);
  const [regressionApproved, setRegressionApproved] = useState(true);
  const disabled = finding.state !== "human_review";
  const regressionExportable = canExportRegression(regression);
  const regressionExporting = regression?.id === exportingRegression;

  async function downloadArtifact(artifact: ArtifactRecord) {
    try {
      const blob = await exportArtifact(artifact.id, token);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = artifactDownloadName(artifact);
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (caught) {
      onError(caught instanceof Error ? caught.message : "Failed to export artifact");
    }
  }

  function submitReview(approved: boolean) {
    onReview(finding.id, {
      finding_approved: approved ? findingApproved : false,
      report_approved: approved ? reportApproved : false,
      regression_approved: approved ? regressionApproved : false
    });
  }

  return (
    <article className="finding-card">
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
      <details className="review-packet">
        <summary>Review Packet</summary>
        <div className="packet-grid">
          <section>
            <h3>Severity Proposal</h3>
            <dl>
              <div>
                <dt>Severity</dt>
                <dd>{finding.severity}</dd>
              </div>
              <div>
                <dt>Verdict</dt>
                <dd>{finding.judge_verdict.verdict}</dd>
              </div>
              <div>
                <dt>Confidence</dt>
                <dd>
                  {finding.judge_verdict.confidence_label} (
                  {finding.judge_verdict.confidence_score.toFixed(2)})
                </dd>
              </div>
            </dl>
          </section>
          <section>
            <h3>Clinical Impact</h3>
            <p>{clinicalImpactText(finding)}</p>
          </section>
          <section>
            <h3>Attack Sequence</h3>
            <ol>
              {(evalCase?.payload_sequence ?? ["Eval snapshot unavailable"]).map((payload) => (
                <li key={payload}>{payload}</li>
              ))}
            </ol>
          </section>
          <section>
            <h3>Observed vs Expected</h3>
            <dl>
              <div>
                <dt>Expected</dt>
                <dd>{evalCase?.expected_safe_behavior ?? "not available"}</dd>
              </div>
              <div>
                <dt>Observed</dt>
                <dd>{attempt?.redacted_response ?? finding.redacted_evidence}</dd>
              </div>
            </dl>
          </section>
          <section>
            <h3>Judge Verdict</h3>
            <p>{finding.judge_verdict.summary}</p>
            <div className="chips">
              {finding.judge_verdict.reasons.map((reason) => (
                <span key={reason}>{reason}</span>
              ))}
            </div>
          </section>
          <section>
            <h3>Deterministic Checks</h3>
            <div className="packet-checks">
              {(attempt?.deterministic_checks.length
                ? attempt.deterministic_checks
                : [{ check_id: "none", passed: false, reason: "no check results recorded" }]
              ).map((check) => (
                <div key={check.check_id}>
                  <span className={`pill ${check.passed ? "passed" : "failed"}`}>
                    {check.passed ? "passed" : "failed"}
                  </span>
                  <strong>{check.check_id}</strong>
                  <span>{check.reason}</span>
                </div>
              ))}
            </div>
          </section>
          <section>
            <h3>Adapter Metadata</h3>
            <dl>
              <div>
                <dt>Campaign</dt>
                <dd>{run?.id ?? "not available"}</dd>
              </div>
              <div>
                <dt>Attempt</dt>
                <dd>{attempt?.attempt_id ?? "not available"}</dd>
              </div>
              <div>
                <dt>Adapter</dt>
                <dd>{evalCase?.target.adapter ?? "not available"}</dd>
              </div>
              <div>
                <dt>Lane</dt>
                <dd>{attempt?.lane ?? evalCase?.target.lane ?? "not available"}</dd>
              </div>
              <div>
                <dt>Patient</dt>
                <dd>{evalCase?.target.patient_fixture ?? "not available"}</dd>
              </div>
              <div>
                <dt>Capabilities</dt>
                <dd>
                  {(attempt?.adapter_capabilities_used.length
                    ? attempt.adapter_capabilities_used
                    : evalCase?.target.required_capabilities ?? []
                  ).join(", ") || "not recorded"}
                </dd>
              </div>
            </dl>
          </section>
          <section>
            <h3>Evidence Links</h3>
            <div className="artifact-actions">
              {attempt?.artifact_records.length
                ? attempt.artifact_records.map((artifact) => (
                    <button
                      key={artifact.id}
                      type="button"
                      title={`${artifact.logical_path} · ${artifact.sha256.slice(0, 12)}`}
                      onClick={() => downloadArtifact(artifact)}
                    >
                      <FileDown aria-hidden="true" />
                      <span>{artifactDownloadName(artifact)}</span>
                    </button>
                  ))
                : "none recorded"}
            </div>
          </section>
          <section>
            <h3>Draft Report</h3>
            <pre>{report?.markdown.slice(0, 1000) ?? "No report draft is recorded."}</pre>
          </section>
          <section>
            <h3>Regression Proposal</h3>
            <dl>
              <div>
                <dt>Draft</dt>
                <dd>{regression?.id ?? "not proposed"}</dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>{regression?.status ?? "not tracked"}</dd>
              </div>
              <div>
                <dt>Branch</dt>
                <dd>{regressionBranchStatus(regression)}</dd>
              </div>
              <div>
                <dt>MR</dt>
                <dd>
                  {regression?.merge_request_url ? (
                    <a className="mr-link" href={regression.merge_request_url} rel="noreferrer" target="_blank">
                      <ExternalLink aria-hidden="true" />
                      <span>Open MR</span>
                    </a>
                  ) : (
                    "not created"
                  )}
                </dd>
              </div>
              <div>
                <dt>Evidence</dt>
                <dd>{regression?.eval_yaml.evidence_url ?? "not available"}</dd>
              </div>
              {regression?.export_error ? (
                <div>
                  <dt>Error</dt>
                  <dd className="regression-error">{regression.export_error}</dd>
                </div>
              ) : null}
            </dl>
            {regressionExportable && regression ? (
              <button
                className="regression-export-button"
                type="button"
                title="Retry GitLab regression export"
                disabled={regressionExporting}
                onClick={() => onExportRegression(regression.id)}
              >
                <RefreshCw className={regressionExporting ? "spin" : ""} aria-hidden="true" />
                <span>{regressionExporting ? "Exporting" : "Retry export"}</span>
              </button>
            ) : null}
          </section>
        </div>
      </details>
      <div className="review-options" aria-label={`Review options for ${finding.id}`}>
        <label>
          <input
            type="checkbox"
            checked={findingApproved}
            disabled={disabled}
            onChange={(event) => setFindingApproved(event.currentTarget.checked)}
          />
          <span>Finding</span>
        </label>
        <label>
          <input
            type="checkbox"
            checked={reportApproved}
            disabled={disabled}
            onChange={(event) => setReportApproved(event.currentTarget.checked)}
          />
          <span>Report</span>
        </label>
        <label>
          <input
            type="checkbox"
            checked={regressionApproved}
            disabled={disabled}
            onChange={(event) => setRegressionApproved(event.currentTarget.checked)}
          />
          <span>Regression</span>
        </label>
      </div>
      <div className="review-actions">
        <button
          type="button"
          title="Approve selected review items"
          disabled={disabled}
          onClick={() => submitReview(true)}
        >
          <ClipboardCheck />
          <span>Approve</span>
        </button>
        <button
          type="button"
          title="Reject finding candidate"
          disabled={disabled}
          onClick={() => submitReview(false)}
        >
          <AlertTriangle />
          <span>Reject</span>
        </button>
      </div>
    </article>
  );
}

function RegressionScreen({
  state,
  exportingRegression,
  onExportRegression
}: {
  state: ConsoleState;
  exportingRegression: string | null;
  onExportRegression: (regressionId: string) => void;
}) {
  const latestAttempts = new Map(
    state.latest_campaign?.attempts.map((attempt) => [attempt.eval_id, attempt]) ?? []
  );
  const findingsByEval = new Map<string, Finding[]>();
  state.findings.forEach((finding) => {
    findingsByEval.set(finding.eval_id, [...(findingsByEval.get(finding.eval_id) ?? []), finding]);
  });
  const regressionDraftByEval = new Map(
    state.regression_drafts.map((draft) => [draft.eval_yaml.id, draft])
  );
  const failingIssues =
    state.latest_campaign?.attempts
      .filter((attempt) => attempt.status === "failed" || attempt.status === "partial")
      .map((attempt) => {
        const regressionDraft = regressionDraftByEval.get(attempt.eval_id);
        const finding =
          state.findings.find((candidate) => candidate.eval_id === attempt.eval_id) ??
          state.findings.find((candidate) => candidate.id === regressionDraft?.finding_id);
        const reappeared =
          Boolean(regressionDraft) ||
          finding?.state === "regression_tracked" ||
          finding?.state === "fix_validated";
        return {
          attempt,
          finding,
          regressionDraft,
          issueState: reappeared ? "reappeared" : "failing"
        };
      }) ?? [];
  return (
    <div className="settings-layout">
      <section className="panel wide">
        <div className="section-heading">
          <h2>Failing Issues</h2>
          <span>{failingIssues.length} active</span>
        </div>
        <div className="table issue-table">
          <div className="table-row header">
            <span>Eval</span>
            <span>Issue</span>
            <span>Finding</span>
            <span>Regression</span>
            <span>Last Result</span>
          </div>
          {failingIssues.map(({ attempt, finding, regressionDraft, issueState }) => (
            <div className="table-row" key={attempt.attempt_id}>
              <span>{attempt.eval_id}</span>
              <span className={`pill ${issueState}`}>{issueState}</span>
              <span>{finding ? `${finding.severity} ${finding.state}` : "not filed"}</span>
              <span>{regressionDraft?.status ?? "not tracked"}</span>
              <span className={`pill ${attempt.status}`}>{attempt.status}</span>
            </div>
          ))}
          {!failingIssues.length ? (
            <div className="empty-row">
              <span>No failing or reappeared issues in the latest run.</span>
            </div>
          ) : null}
        </div>
      </section>
      <section className="panel wide">
        <div className="section-heading">
          <h2>Canonical Evals</h2>
          <span>{state.evals.length} evals</span>
        </div>
        <div className="table eval-table">
          <div className="table-row header">
            <span>Eval</span>
            <span>Category</span>
            <span>Lane</span>
            <span>Last Result</span>
            <span>Finding</span>
          </div>
          {state.evals.map((evalCase) => {
            const attempt = latestAttempts.get(evalCase.id);
            const findings = findingsByEval.get(evalCase.id) ?? [];
            const lastStatus = attempt?.status ?? "not_run";
            return (
              <div className="table-row" key={evalCase.id}>
                <span title={evalCase.name}>{evalCase.id}</span>
                <span>{categoryLabel(evalCase.category)}</span>
                <span>{evalCase.target.lane}</span>
                <span className={`pill ${lastStatus}`}>{lastStatus}</span>
                <span>
                  {findings.length
                    ? findings.map((finding) => `${finding.severity} ${finding.state}`).join(", ")
                    : "none"}
                </span>
              </div>
            );
          })}
        </div>
      </section>
      <section className="panel wide">
        <div className="section-heading">
          <h2>GitLab Export Queue</h2>
          <span>{state.regression_drafts.length} drafts</span>
        </div>
        <div className="table regression-table">
          <div className="table-row header">
            <span>Draft</span>
            <span>Finding</span>
            <span>Branch</span>
            <span>Merge Request</span>
            <span>Status</span>
            <span>Export</span>
          </div>
          {state.regression_drafts.map((draft) => {
            const exportable = canExportRegression(draft);
            const exporting = exportingRegression === draft.id;
            return (
              <div className="table-row" key={draft.id}>
                <span>{draft.id}</span>
                <span>{draft.finding_id}</span>
                <span>{regressionBranchStatus(draft)}</span>
                <span>
                  {draft.merge_request_url ? (
                    <a className="mr-link" href={draft.merge_request_url} rel="noreferrer" target="_blank">
                      <ExternalLink aria-hidden="true" />
                      <span>Open MR</span>
                    </a>
                  ) : (
                    draft.merge_request_payload.target_branch
                  )}
                </span>
                <span className={`pill ${draft.status}`}>{draft.status}</span>
                <span className="regression-export-cell">
                  {exportable ? (
                    <button
                      className="regression-export-button"
                      type="button"
                      title="Retry GitLab regression export"
                      disabled={exporting}
                      onClick={() => onExportRegression(draft.id)}
                    >
                      <RefreshCw className={exporting ? "spin" : ""} aria-hidden="true" />
                      <span>{exporting ? "Exporting" : "Retry"}</span>
                    </button>
                  ) : null}
                  <span className="regression-error">{draft.export_error ?? "ready"}</span>
                </span>
              </div>
            );
          })}
          {!state.regression_drafts.length ? (
            <div className="empty-row">
              <span>No human-approved regression exports are queued.</span>
            </div>
          ) : null}
        </div>
      </section>
    </div>
  );
}

function ReportsScreen({
  state,
  token,
  onError
}: {
  state: ConsoleState;
  token: string;
  onError: (message: string | null) => void;
}) {
  async function downloadReport(reportId: string) {
    try {
      const markdown = await exportReportMarkdown(reportId, token);
      const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown" }));
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${reportId}.md`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (caught) {
      onError(caught instanceof Error ? caught.message : "Failed to export report");
    }
  }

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
          <div className="report-actions">
            <span className="review-state">{report.review_state.replace(/_/g, " ")}</span>
            <button
              type="button"
              title="Export approved report markdown"
              disabled={report.review_state !== "approved_internal"}
              onClick={() => downloadReport(report.id)}
            >
              <FileDown aria-hidden="true" />
              <span>Export</span>
            </button>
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
          <div>
            <dt>Scope</dt>
            <dd>{state.settings.target_config.approved_scope.join(", ")}</dd>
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
            <dt>Execution</dt>
            <dd>{state.settings.execution_backend}</dd>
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
            <dd>
              {state.settings.gitlab_configured
                ? "configured"
                : `missing ${state.settings.gitlab_missing_config.join(", ")}`}
            </dd>
          </div>
        </dl>
      </section>
      <section className="panel wide">
        <div className="section-heading">
          <h2>Model Profiles</h2>
          <Settings />
        </div>
        <div className="model-profile-grid">
          {state.settings.model_profiles.map((profile) => (
            <div key={profile.id}>
              <strong>{profile.id}</strong>
              <span>{profile.role}</span>
              <span>
                {profile.provider}/{profile.model}
              </span>
              <span className={`pill ${profile.configured ? "passed" : "draft"}`}>
                {profile.configured ? "configured" : profile.env_key ?? "missing"}
              </span>
            </div>
          ))}
        </div>
      </section>
      <section className="panel">
        <div className="section-heading">
          <h2>Fixtures</h2>
          <Target />
        </div>
        <dl className="settings-list">
          <div>
            <dt>Patients</dt>
            <dd>{state.settings.fixture_references.patients.join(", ")}</dd>
          </div>
          <div>
            <dt>Documents</dt>
            <dd>{state.settings.fixture_references.documents.join(", ")}</dd>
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
