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

export async function getMyCampaigns(): Promise<Campaign[]> {
  const response = await api.get("/api/campaigns/mine");
  return response.data;
}

export async function getCampaign(campaignId: string): Promise<Campaign> {
  const response = await api.get<Campaign>(`/api/campaigns/${campaignId}`);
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
  total_budget: string;
  acceptance_strategy: "auto_48h" | "auditor_required";
  status: "draft" | "active" | "paused" | "finished";
}): Promise<Campaign> {
  const response = await api.post("/api/campaigns", {
    title: payload.title,
    description: payload.description,
    acceptance_strategy: payload.acceptance_strategy === "auto_48h" ? "auto_accept" : "auditor_required",
  });
  return response.data;
}
