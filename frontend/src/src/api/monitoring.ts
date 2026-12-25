import { api } from "@/api/axiosClient";

export type ContainerInfo = {
  id: string;
  name: string;
  state: string;
  status: string;
  image: string;
};

export type ContainerStats = {
  memory_usage_mb: number;
  memory_limit_mb: number;
  memory_percent: number;
  cpu_percent: number;
};

export type HealthCheck = {
  status: "ok" | "degraded" | "down" | string;
  checks: {
    disk: { free_percent: number };
    db: { ok: boolean; info: string | null };
    redis: { ok: boolean; info: string | null };
  };
};

export type PrivacyMonitoring = {
  task_retention_days: number;
  account_anonymization_delay_days: number;
  pending_account_anonymizations: number;
  pending_account_closures: number;
  pending_campaign_retention: number;
  recent_runs: {
    id: string;
    job_name: string;
    status: string;
    started_at: string;
    completed_at: string | null;
    processed_count: number;
    error_type: string | null;
  }[];
  recent_file_accesses: {
    file_id: string;
    user_id: string | null;
    username: string | null;
    timestamp: string;
  }[];
};

export async function getPrivacyMonitoring(): Promise<PrivacyMonitoring> {
  const response = await api.get<PrivacyMonitoring>("/api/privacy");
  return response.data;
}

export type StripeClosure = {
  id: string;
  account_id: string;
  created_at: string;
  next_attempt_at: string | null;
  waiting_since: string | null;
  failure_count: number;
  last_error: string | null;
};

export async function getStripeClosures(): Promise<StripeClosure[]> {
  const response = await api.get<StripeClosure[]>("/api/privacy/stripe-closures");
  return response.data;
}

export async function getHealthCheck(): Promise<HealthCheck> {
  const response = await api.get<HealthCheck>("/api/health");
  return response.data;
}

export async function getContainers(): Promise<ContainerInfo[]> {
  const response = await api.get<ContainerInfo[]>("/api/containers/");
  return response.data;
}

export async function getContainerLogs(name: string, tail = 100): Promise<string[]> {
  const response = await api.get<string[]>(
    `/api/containers/${encodeURIComponent(name)}/logs`,
    { params: { tail } },
  );
  return response.data;
}

export async function getContainerStats(name: string): Promise<ContainerStats> {
  const response = await api.get<ContainerStats>(
    `/api/containers/${encodeURIComponent(name)}/stats`,
  );
  return response.data;
}
