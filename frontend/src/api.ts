import type { CampaignRun, ConsoleState } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE ?? "";

function authHeaders(token: string) {
  return { Authorization: `Bearer ${token}` };
}

export interface ReviewDecision {
  finding_approved: boolean;
  report_approved: boolean;
  regression_approved: boolean;
  rationale?: string;
}

export async function login(password: string): Promise<string> {
  const response = await fetch(`${API_BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password })
  });
  if (!response.ok) {
    throw new Error(`Login failed: ${response.status}`);
  }
  const payload = (await response.json()) as { token: string };
  return payload.token;
}

export async function fetchConsoleState(token: string): Promise<ConsoleState> {
  const response = await fetch(`${API_BASE}/api/operator-console`, {
    headers: authHeaders(token)
  });
  if (!response.ok) {
    throw new Error(`Failed to load console state: ${response.status}`);
  }
  return response.json();
}

export async function startCampaign(presetId: string, token: string): Promise<CampaignRun> {
  const response = await fetch(`${API_BASE}/api/campaigns/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders(token) },
    body: JSON.stringify({ preset_id: presetId })
  });
  if (!response.ok) {
    throw new Error(`Failed to start campaign: ${response.status}`);
  }
  return response.json();
}

export async function cancelCampaign(campaignId: string, token: string): Promise<CampaignRun> {
  const response = await fetch(`${API_BASE}/api/campaigns/${campaignId}/cancel`, {
    method: "POST",
    headers: authHeaders(token)
  });
  if (!response.ok) {
    throw new Error(`Failed to cancel campaign: ${response.status}`);
  }
  return response.json();
}

export async function reviewFinding(
  findingId: string,
  decision: ReviewDecision,
  token: string
): Promise<CampaignRun> {
  const response = await fetch(`${API_BASE}/api/findings/${findingId}/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders(token) },
    body: JSON.stringify(decision)
  });
  if (!response.ok) {
    throw new Error(`Failed to review finding: ${response.status}`);
  }
  return response.json();
}

export async function exportRegression(regressionId: string, token: string): Promise<CampaignRun> {
  const response = await fetch(`${API_BASE}/api/regressions/${regressionId}/export`, {
    method: "POST",
    headers: authHeaders(token)
  });
  if (!response.ok) {
    throw new Error(`Failed to export regression: ${response.status}`);
  }
  return response.json();
}

export async function exportReportMarkdown(reportId: string, token: string): Promise<string> {
  const response = await fetch(`${API_BASE}/api/reports/${reportId}/markdown`, {
    headers: authHeaders(token)
  });
  if (!response.ok) {
    throw new Error(`Failed to export report: ${response.status}`);
  }
  return response.text();
}

export async function exportArtifact(artifactId: string, token: string): Promise<Blob> {
  const response = await fetch(`${API_BASE}/api/artifacts/${artifactId}`, {
    headers: authHeaders(token)
  });
  if (!response.ok) {
    throw new Error(`Failed to export artifact: ${response.status}`);
  }
  return response.blob();
}
