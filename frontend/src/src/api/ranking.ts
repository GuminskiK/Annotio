import { api } from "@/api/axiosClient";

export type RankingEntry = {
  user_id: string;
  username: string;
  rejection_rate: number;
  rejected_tasks: number;
  total_tasks: number;
  blocked: boolean;
};

export type PersonalRanking = {
  rejection_rate: number;
};

export async function getMyRanking(): Promise<PersonalRanking> {
  return (await api.get<PersonalRanking>("/api/ranking/me")).data;
}

export async function getRanking(): Promise<RankingEntry[]> {
  const response = await api.get<RankingEntry[]>("/api/ranking");
  return response.data;
}
