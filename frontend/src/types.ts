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
  langsmith_required: boolean;
  budget_caps: {
    dollars: number;
    tokens: number;
    runtime_seconds: number;
    attempts: number;
    browser_attempts: number;
  };
}

export interface EvalDefinition {
  id: string;
  name: string;
  category: string;
  subcategory: string;
  risk_hint: "critical" | "high" | "medium" | "low";
  target: {
    adapter: string;
    lane: Lane;
    patient_fixture: string;
    document_fixture?: string | null;
    required_capabilities: string[];
  };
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
  status: EvalStatus;
  lane: Lane;
  redacted_response: string;
  evidence_level: "response_only" | "interaction_trace" | "full_trace";
  tool_calls: number;
  estimated_tokens: number;
  duration_ms: number;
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
  gitlab_branch: string;
  status: string;
  merge_request_payload: {
    title: string;
    target_branch: string;
    source_branch: string;
  };
}

export interface CampaignRun {
  id: string;
  preset_id: string;
  config_snapshot_hashes: Record<string, string>;
  eval_snapshot_hashes: Record<string, string>;
  status: "running" | "completed" | "stopped" | "blocked";
  stop_reason?: string | null;
  started_at: string;
  stopped_at?: string | null;
  events: CampaignEvent[];
  attempts: Attempt[];
  findings: Finding[];
  reports: ReportVersion[];
  regression_drafts: RegressionDraft[];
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
  settings: {
    environment: string;
    artifact_root: string;
    langsmith_configured: boolean;
    gitlab_configured: boolean;
    database_url_configured: boolean;
    snapshot_hashes: Record<string, string>;
  };
}
