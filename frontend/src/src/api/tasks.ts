import { api } from "@/api/axiosClient";

export type TaskContentType = "text" | "image" | "video";
export type TaskAnswerType = "text" | "single_choice" | "multiple_choice";

export type Task = {
  id: string;
  campaign_id: string;
  campaign_title?: string;
  owner_id: string;
  reward: string;
  time_limit_minutes: number;
  required_assignments: number;
  task_content_type: TaskContentType;
  task_answer_type: TaskAnswerType;
  data_json: Record<string, unknown>;
};

export type TaskPage = {
  items: Task[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
};

export type AssignmentView = {
  assignment_id: string;
  task_id: string;
  status: string;
  expires_at: string;
  task_content_type: TaskContentType;
  task_answer_type: TaskAnswerType;
  data_json: { instruction?: string; options?: string[]; [key: string]: unknown };
  resource_files: { id: string; original_name: string; url: string }[];
  result_data_json?: { answer?: string | string[] };
};

export type Assignment = { id: string; token: string };

export async function reserveTask(taskId: string): Promise<Assignment> {
  const response = await api.post("/api/task_assignments/reserve", { task_id: taskId });
  return response.data;
}

export async function getAssignmentView(assignmentId: string): Promise<AssignmentView> {
  const response = await api.get(`/api/task_assignments/${assignmentId}/view`);
  return response.data;
}

export async function submitTask(token: string, answer: string | string[]) {
  const response = await api.post(`/api/task_assignments/submit/${token}`, { answer });
  return response.data;
}

export async function reviewAssignment(assignmentId: string, action: "accept" | "reject") {
  const response = await api.post(`/api/task_assignments/${action}/${assignmentId}`);
  return response.data;
}

export type TaskFilters = {
  page: number;
  page_size: number;
  reward_min?: string;
  reward_max?: string;
  time_limit_min?: string;
  time_limit_max?: string;
  reward_order?: "asc" | "desc";
  time_order?: "asc" | "desc";
  task_content_type?: TaskContentType;
  task_answer_type?: TaskAnswerType;
  owner_id?: string;
  campaign_id?: string;
  available_only?: boolean;
};

export async function listTasks(filters: TaskFilters): Promise<TaskPage> {
  const params = Object.fromEntries(Object.entries(filters).filter(([, value]) => value !== "" && value !== undefined));
  const response = await api.get("/api/tasks", { params });
  return response.data;
}

export async function getMyTasks(): Promise<Task[]> {
  const response = await api.get<Task[]>("/api/tasks/mine");
  return response.data;
}

export async function getTask(taskId: string): Promise<Task> {
  const response = await api.get<Task>(`/api/tasks/${taskId}`);
  return response.data;
}

export type TaskStats = {
  task_id: string;
  campaign_id: string;
  required_assignments: number;
  accepted_assignments: number;
  submitted_assignments: number;
  reserved_assignments: number;
  rejected_assignments: number;
  expired_assignments: number;
  progress_percentage: number;
};

export async function getTaskStats(taskId: string): Promise<TaskStats> {
  const response = await api.get<TaskStats>(`/api/stats/task/${taskId}`);
  return response.data;
}

export async function exportTaskResults(taskId: string): Promise<{ task_id: string; results: unknown[] }> {
  return (await api.get(`/api/export/task/${taskId}`)).data;
}

export async function exportCampaignResults(
  campaignId: string,
): Promise<{ campaign_id: string; results: { task_id: string; results: unknown[] }[] }> {
  return (await api.get(`/api/export/campaign/${campaignId}`)).data;
}

export async function createTask(payload: Omit<Task, "id" | "owner_id">): Promise<Task> {
  const response = await api.post("/api/tasks", payload);
  return response.data;
}

export async function uploadTaskFiles(taskId: string, files: File[]) {
  const formData = new FormData();
  files.forEach((file) => formData.append("files", file));
  const response = await api.post(`/api/tasks/${taskId}/files`, formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return response.data;
}
