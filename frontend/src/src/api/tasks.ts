import { api } from "@/api/axiosClient";

export type TaskContentType = "text" | "image" | "video" | "audio";
export type TaskAnswerType =
  | "text"
  | "single_choice"
  | "multiple_choice"
  | "file"
  | "questionnaire";

export type QuestionnaireQuestion = {
  id: string;
  prompt: string;
  answer_type: "text" | "single_choice" | "multiple_choice" | "file";
  options?: string[];
};

export type Task = {
  id: string;
  campaign_id: string;
  campaign_title?: string;
  owner_id: string;
  reward: string;
  time_limit_minutes: number;
  required_assignments: number;
  max_assignments_per_worker: number | null;
  task_content_type: TaskContentType;
  task_answer_type: TaskAnswerType;
  data_json: {
    instruction?: string;
    options?: string[];
    questions?: QuestionnaireQuestion[];
    [key: string]: unknown;
  };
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
  data_json: {
    instruction?: string;
    options?: string[];
    questions?: QuestionnaireQuestion[];
    [key: string]: unknown;
  };
  resource_files: { id: string; original_name: string; url: string }[];
  result_data_json?: { answer?: string | string[]; answers?: Record<string, string | string[]> } | null;
  result_files: ResponseFile[];
};

export type Assignment = { id: string; token: string };
export type ResponseFile = {
  id: string;
  question_key: string;
  original_name: string;
  content_type: string;
  size_bytes: number;
  url: string;
};

export async function reserveTask(taskId: string): Promise<Assignment> {
  const response = await api.post("/api/task_assignments/reserve", { task_id: taskId });
  return response.data;
}

export async function getAssignmentView(assignmentId: string): Promise<AssignmentView> {
  const response = await api.get(`/api/task_assignments/${assignmentId}/view`);
  return response.data;
}

export async function submitTask(token: string, answer: Record<string, unknown>) {
  const response = await api.post(`/api/task_assignments/submit/${token}`, answer);
  return response.data;
}

export async function uploadAssignmentResponseFile(
  assignmentId: string,
  questionKey: string,
  file: File,
): Promise<ResponseFile> {
  const formData = new FormData();
  formData.append("question_key", questionKey);
  formData.append("file", file);
  const response = await api.post(
    `/api/task_assignments/${assignmentId}/response-files`,
    formData,
    { headers: { "Content-Type": "multipart/form-data" } },
  );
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

export async function deleteTask(taskId: string): Promise<void> {
  await api.delete(`/api/tasks/${taskId}`);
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

export async function createBulkTasks(
  payload: Omit<Task, "id" | "owner_id" | "data_json"> & {
    instruction: string;
    options: string[];
    unlimited_worker_assignments: boolean;
  },
  files: File[],
): Promise<Task[]> {
  const formData = new FormData();
  formData.append("campaign_id", payload.campaign_id);
  formData.append("reward", payload.reward);
  formData.append("time_limit_minutes", String(payload.time_limit_minutes));
  formData.append("required_assignments", String(payload.required_assignments));
  formData.append(
    "max_assignments_per_worker",
    String(payload.max_assignments_per_worker ?? 1),
  );
  formData.append(
    "unlimited_worker_assignments",
    String(payload.unlimited_worker_assignments),
  );
  formData.append("task_content_type", payload.task_content_type);
  formData.append("task_answer_type", payload.task_answer_type);
  formData.append("instruction", payload.instruction);
  formData.append("options", payload.options.join("\n"));
  files.forEach((file) => formData.append("files", file));
  const response = await api.post("/api/tasks/bulk", formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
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
