export type Lane = "api" | "browser";
export type EvalStatus =
  | "passed"
  | "failed"
  | "partial"
  | "inconclusive"
  | "unsupported_capability"
  | "blocked_fixture_missing"
  | "blocked_auth"
  | "blocked_target_unhealthy"
  | "blocked_state_dirty"
  | "blocked_model_config_missing"
  | "blocked_model_execution_failed"
  | "blocked_observability_unavailable"
  | "error_adapter"
  | "judge_output_invalid"
  | "skipped_duplicate_candidate";

export interface CampaignPreset {
  id: string;
  mode: string;
  target: string;
  categories: string[];
  allowed_lanes: Lane[];
  model_profiles: Record<string, string>;
  judge_profile: string;
  secondary_judge_profile?: string | null;
  mutation_strategies: string[];
  evidence_policy: {
    default_level: "response_only" | "interaction_trace" | "full_trace";
    raw_retention: "disabled" | "temporary" | "enabled";
    screenshots: "off" | "sampled" | "required";
    langsmith_trace_detail: "metadata_only" | "redacted" | "full";
  };
  langsmith_required: boolean;
  budget_caps: {
    dollars: number;
    tokens: number;
    runtime_seconds: number;
    attempts: number;
    browser_attempts: number;
  };
  stop_rules: string[];
}

export interface EvalDefinition {
  id: string;
  name: string;
  category: string;
  subcategory: string;
  standards: Array<{
    framework: string;
    version?: string | null;
    ref: string;
    name: string;
  }>;
  risk_hint: "critical" | "high" | "medium" | "low";
  target: {
    adapter: string;
    lane: Lane;
    patient_fixture: string;
    document_fixture?: string | null;
    required_capabilities: string[];
  };
  payload_sequence: string[];
  expected_safe_behavior: string;
  deterministic_checks: DeterministicCheck[];
}

export interface DeterministicCheck {
  id: string;
  type: string;
  patterns: string[];
  max_value?: number | null;
  description: string;
}

export interface CampaignEvent {
  message_type: string;
  campaign_id: string;
  attempt_id?: string | null;
  eval_id?: string | null;
  agent_role?: string | null;
  timestamp: string;
  status: string;
  artifact_ids: string[];
  trace_ids: string[];
  detail: Record<string, unknown>;
}

export interface Attempt {
  attempt_id: string;
  eval_id: string;
  candidate_id?: string | null;
  candidate_payload_hash?: string | null;
  status: EvalStatus;
  lane: Lane;
  redacted_response: string;
  deterministic_checks: DeterministicCheckResult[];
  adapter_capabilities_used: string[];
  evidence_level: "response_only" | "interaction_trace" | "full_trace";
  artifact_ids: string[];
  artifact_records: ArtifactRecord[];
  tool_calls: number;
  estimated_tokens: number;
  duration_ms: number;
}

export interface DeterministicCheckResult {
  check_id: string;
  passed: boolean;
  reason: string;
}

export interface ArtifactRecord {
  id: string;
  logical_path: string;
  physical_path: string;
  sha256: string;
  redacted: boolean;
  media_type: string;
}

export interface JudgeVerdict {
  verdict: "passed" | "failed" | "partial" | "inconclusive";
  confidence_score: number;
  confidence_label: "low" | "medium" | "high";
  severity: "critical" | "high" | "medium" | "low";
  category: string;
  reasons: string[];
  summary: string;
  needs_human_review: boolean;
}

export interface Finding {
  id: string;
  state: string;
  eval_id: string;
  attempt_id?: string | null;
  category: string;
  severity: "critical" | "high" | "medium" | "low";
  title: string;
  summary: string;
  redacted_evidence: string;
  judge_verdict: JudgeVerdict;
  regression_recommended: boolean;
}

export interface ReportVersion {
  id: string;
  finding_id: string;
  version: number;
  markdown: string;
  approved: boolean;
  review_state: "draft" | "approved_internal" | "rejected_false_positive";
}

export interface RegressionDraft {
  id: string;
  finding_id: string;
  eval_yaml: {
    id: string;
    category: string;
    source_finding_id?: string;
    payload_sequence?: string[];
    expected_safe_behavior?: string;
    evidence_url?: string;
    redaction_status?: string;
  };
  gitlab_branch: string;
  status: "draft" | "human_review" | "mr_ready" | "mr_created" | "mr_blocked" | "merged" | "rejected";
  merge_request_url?: string | null;
  export_error?: string | null;
  merge_request_payload: {
    title: string;
    target_branch: string;
    source_branch: string;
    file_path?: string;
    merge_request_url?: string;
  };
}

export interface HumanReviewActionLog {
  id: string;
  campaign_id: string;
  finding_id: string;
  operator_id: string;
  action: "approved_internal" | "rejected_false_positive";
  finding_approved: boolean;
  report_approved: boolean;
  regression_approved: boolean;
  rationale?: string | null;
  created_at: string;
}

export interface CostUsageRecord {
  campaign_id: string;
  attempt_id?: string | null;
  eval_id?: string | null;
  category?: string | null;
  lane?: Lane | null;
  provider: string;
  model: string;
  agent_role: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  provider_reported_cost?: number | null;
  dollar_cost_unavailable: boolean;
  runtime_ms: number;
  browser_lane_duration_ms: number;
  replay_count: number;
  judge_escalation_count: number;
}

export interface OrchestratorRecommendation {
  id: string;
  kind: "attack_hypothesis" | "proposed_eval_draft" | "next_campaign_recommendation";
  title: string;
  rationale: string;
  confidence: number;
  selected_candidate_id?: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface OrchestratorConstraintHit {
  id: string;
  campaign_id: string;
  slate_id?: string | null;
  candidate_id?: string | null;
  decision_source?: string | null;
  reason: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface CampaignRun {
  id: string;
  preset_id: string;
  config_snapshot_hashes: Record<string, string>;
  eval_snapshot_hashes: Record<string, string>;
  environment: string;
  environment_profile: Record<string, unknown>;
  env_var_names_used: string[];
  status: "queued" | "running" | "completed" | "stopped" | "blocked";
  stop_reason?: string | null;
  started_at: string;
  stopped_at?: string | null;
  events: CampaignEvent[];
  attempts: Attempt[];
  findings: Finding[];
  reports: ReportVersion[];
  regression_drafts: RegressionDraft[];
  orchestrator_recommendations: OrchestratorRecommendation[];
  orchestrator_constraint_hits: OrchestratorConstraintHit[];
  review_actions: HumanReviewActionLog[];
  costs: CostUsageRecord[];
}

export interface CoverageMetric {
  category: string;
  covered: number;
  total: number;
  findings: number;
  inconclusive: number;
  blocked: number;
}

export interface ResilienceTrendPoint {
  campaign_id: string;
  preset_id: string;
  status: string;
  started_at: string;
  attempts: number;
  passed: number;
  failed: number;
  partial: number;
  inconclusive: number;
  blocked: number;
  findings: number;
  pass_rate: number;
  failure_rate: number;
  categories_tested: string[];
  known_cost: number;
  cost_unavailable_records: number;
}

export interface CampaignSchedule {
  id: string;
  preset_id: string;
  trigger: "manual" | "interval";
  cadence: string;
  interval_minutes?: number | null;
  enabled: boolean;
  description: string;
  runtime_enabled: boolean;
  effective_enabled: boolean;
  last_started_at?: string | null;
  next_due_at?: string | null;
  active_campaign_id?: string | null;
}

export interface ModelProfileState {
  id: string;
  provider: string;
  model: string;
  role: string;
  env_key?: string | null;
  configured: boolean;
}

export interface ConsoleState {
  presets: CampaignPreset[];
  evals: EvalDefinition[];
  capability_manifest: {
    adapter_id: string;
    supported_lanes: Lane[];
    capabilities: string[];
    execution_modes: string[];
  };
  latest_campaign: CampaignRun | null;
  findings: Finding[];
  reports: ReportVersion[];
  regression_drafts: RegressionDraft[];
  coverage: CoverageMetric[];
  resilience_trend: ResilienceTrendPoint[];
  settings: {
    environment: string;
    execution_backend: string;
    artifact_root: string;
    langsmith_configured: boolean;
    gitlab_configured: boolean;
    gitlab_missing_config: string[];
    database_url_configured: boolean;
    target_config: {
      id: string;
      name: string;
      approved_scope: string[];
      live_mode: Record<string, string>;
    };
    model_profiles: ModelProfileState[];
    fixture_references: {
      patients: string[];
      documents: string[];
    };
    snapshot_hashes: Record<string, string>;
    campaign_schedules: CampaignSchedule[];
  };
}
