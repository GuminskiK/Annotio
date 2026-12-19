import { api } from "@/api/axiosClient";

export type AssignmentHistory = {
  id: string;
  task_id: string;
  task_title: string;
  status: string;
  expires_at: string;
  reserved_at: string;
  submitted_at: string | null;
  rejected_at: string | null;
  dispute_id: string | null;
  dispute_status: string | null;
  dispute_reason: string | null;
};

export type AssignmentStats = {
  total: number;
  active: number;
  completed: number;
  disputed: number;
  rejected: number;
  expired: number;
};

export type AuditorReviewQueueItem = {
  assignment_id: string;
  task_id: string;
  campaign_id: string;
  campaign_title: string;
  instruction: string;
  submitted_at: string | null;
  auto_accept_at: string | null;
};

export async function getMyAssignments(): Promise<AssignmentHistory[]> {
  return (await api.get<AssignmentHistory[]>("/api/task_assignments/mine")).data;
}

export async function getMyAssignmentStats(): Promise<AssignmentStats> {
  return (await api.get<AssignmentStats>("/api/task_assignments/mine/stats")).data;
}

export async function getAuditorReviewQueue(): Promise<AuditorReviewQueueItem[]> {
  return (await api.get<AuditorReviewQueueItem[]>("/api/task_assignments/review-queue")).data;
}

export async function disputeAssignment(assignmentId: string, workerReason: string) {
  return (
    await api.post(`/api/task_assignments/dispute/${assignmentId}`, {
      worker_reason: workerReason,
    })
  ).data;
}
