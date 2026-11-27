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

export async function getMyCampaigns(): Promise<Campaign[]> {
  const response = await api.get("/api/campaigns/mine");
  return response.data;
}

export async function getCampaign(campaignId: string): Promise<Campaign> {
  const response = await api.get<Campaign>(`/api/campaigns/${campaignId}`);
  return response.data;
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
