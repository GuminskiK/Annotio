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
