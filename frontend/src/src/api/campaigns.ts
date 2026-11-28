import { api } from "@/api/axiosClient";

export type Campaign = {
  id: string;
  client_id: string;
  title: string;
  description: string;
  locked_budget: string;
  acceptance_strategy: "auto_accept" | "auditor_required";
  status: "draft" | "active" | "paused" | "finished";
};

export type CampaignAuditor = {
  auditor_id: string;
  username: string;
};

export type WorkerCampaignView = {
  campaign_id: string;
  title: string;
  description: string;
  creator_username: string;
  creator_rejection_rate: number | null;
  stats: {
    total_tasks: number;
    total_required_assignments: number;
    total_accepted_assignments: number;
    total_submitted_assignments: number;
    total_reserved_assignments: number;
    total_rejected_assignments: number;
    total_expired_assignments: number;
    overall_progress_percentage: number;
  };
};

export async function getMyCampaigns(): Promise<Campaign[]> {
  const response = await api.get("/api/campaigns/mine");
  return response.data;
}

export async function getCampaign(campaignId: string): Promise<Campaign> {
  const response = await api.get<Campaign>(`/api/campaigns/${campaignId}`);
  return response.data;
}

export async function getWorkerCampaignView(campaignId: string): Promise<WorkerCampaignView> {
  return (await api.get<WorkerCampaignView>(`/api/campaigns/${campaignId}/worker-view`)).data;
}

export async function activateCampaign(campaignId: string): Promise<Campaign> {
  const response = await api.patch<Campaign>(`/api/campaigns/${campaignId}/activate`);
  return response.data;
}

export async function getCampaignAuditors(campaignId: string): Promise<CampaignAuditor[]> {
  return (await api.get<CampaignAuditor[]>(`/api/campaigns/${campaignId}/auditors`)).data;
}

export async function inviteCampaignAuditor(
  campaignId: string,
  username: string,
): Promise<CampaignAuditor> {
  return (
    await api.post<CampaignAuditor>(`/api/campaigns/${campaignId}/auditors`, { username })
  ).data;
}

export async function removeCampaignAuditor(campaignId: string, auditorId: string): Promise<void> {
  await api.delete(`/api/campaigns/${campaignId}/auditors/${auditorId}`);
}

export async function createCampaign(payload: {
  title: string;
  description: string;
  acceptance_strategy: "auto_48h" | "auditor_required";
}): Promise<Campaign> {
  const response = await api.post("/api/campaigns", {
    title: payload.title,
    description: payload.description,
    acceptance_strategy: payload.acceptance_strategy === "auto_48h" ? "auto_accept" : "auditor_required",
  });
  return response.data;
}
