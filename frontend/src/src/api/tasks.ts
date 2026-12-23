import { api } from "@/api/axiosClient";
import type {
  Assignment, AssignmentView, ExportJob, Task, TaskAnswerType, TaskContentType,
  TaskFilters, TaskPage, TaskResource, TaskStats,
} from "./taskTypes";

export type * from "./taskTypes";
export type { UploadFileIdentity } from "./taskUploadTypes";
export { uploadTaskFile, clearTaskFileUploadState, uploadAssignmentResponseFile } from "./taskUploads";

export async function reserveTask(taskId: string): Promise<Assignment> {
  const response = await api.post("/api/task_assignments/reserve", { task_id: taskId });
  return response.data;
}

export async function saveAssignmentDraft(
  assignmentId: string,
  draft: Record<string, unknown>,
): Promise<{ draft_updated_at: string }> {
  const response = await api.put(
    `/api/task_assignments/${assignmentId}/draft`,
    { draft_data_json: draft },
  );
  return response.data;
}

export async function deleteAssignmentResponseFile(
  assignmentId: string,
  fileId: string,
): Promise<void> {
  await api.delete(
    `/api/task_assignments/${assignmentId}/response-files/${fileId}`,
  );
}

export async function getAssignmentView(assignmentId: string): Promise<AssignmentView> {
  const response = await api.get(`/api/task_assignments/${assignmentId}/view`);
  return response.data;
}

export async function submitTask(assignmentId: string, answer: Record<string, unknown>) {
  const response = await api.post(
    `/api/task_assignments/submit/${assignmentId}`,
    answer,
  );
  return response.data;
}

export async function reviewAssignment(
  assignmentId: string,
  action: "accept" | "reject",
  reason?: string,
) {
  const response = await api.post(
    `/api/task_assignments/${action}/${assignmentId}`,
    action === "reject" ? { reason } : undefined,
  );
  return response.data;
}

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

export async function deactivateTask(taskId: string): Promise<Task> {
  return (await api.patch<Task>(`/api/tasks/${taskId}/deactivate`)).data;
}

export async function getTaskResources(taskId: string): Promise<TaskResource[]> {
  return (await api.get<TaskResource[]>(`/api/tasks/${taskId}/resources`)).data;
}

export async function updateTask(
  taskId: string,
  payload: {
    data_json?: Task["data_json"];
    reward?: string;
    time_limit_minutes?: number;
    required_assignments?: number;
    max_assignments_per_worker?: number | null;
    task_content_type?: TaskContentType;
    task_answer_type?: TaskAnswerType;
  },
): Promise<Task> {
  return (await api.patch<Task>(`/api/tasks/${taskId}`, payload)).data;
}

export async function getTaskStats(taskId: string): Promise<TaskStats> {
  const response = await api.get<TaskStats>(`/api/stats/task/${taskId}`);
  return response.data;
}

export async function exportTaskResults(
  taskId: string,
  newOnly = false,
): Promise<{ task_id: string; results: unknown[] }> {
  return (await api.get(`/api/export/task/${taskId}`, {
    params: { new_only: newOnly },
  })).data;
}

export async function exportCampaignResults(
  campaignId: string,
  newOnly = false,
): Promise<{ campaign_id: string; results: { task_id: string; results: unknown[] }[] }> {
  return (await api.get(`/api/export/campaign/${campaignId}`, {
    params: { new_only: newOnly },
  })).data;
}

export async function createTaskZipExport(
  taskId: string,
  newOnly: boolean,
): Promise<ExportJob> {
  return (await api.post<ExportJob>(`/api/export/task/${taskId}/zip`, {
    new_only: newOnly,
  })).data;
}

export async function createCampaignZipExport(
  campaignId: string,
  newOnly: boolean,
): Promise<ExportJob> {
  return (await api.post<ExportJob>(`/api/export/campaign/${campaignId}/zip`, {
    new_only: newOnly,
  })).data;
}

export async function listExportJobs(): Promise<ExportJob[]> {
  return (await api.get<ExportJob[]>("/api/export/jobs")).data;
}

export async function retryExportJob(jobId: string): Promise<ExportJob> {
  return (await api.post<ExportJob>(`/api/export/jobs/${jobId}/retry`)).data;
}

export async function confirmExportJob(jobId: string): Promise<ExportJob> {
  return (await api.post<ExportJob>(`/api/export/jobs/${jobId}/confirm`)).data;
}

export function downloadExportJob(jobId: string): void {
  window.location.assign(`/api/export/jobs/${jobId}/download`);
}

export async function createTask(
  payload: Omit<Task, "id" | "owner_id" | "active"> & {
    source_task_id?: string;
    source_resource_ids?: string[];
  },
): Promise<Task> {
  const response = await api.post("/api/tasks", payload);
  return response.data;
}

export async function createBulkTasks(
  payload: Omit<Task, "id" | "owner_id" | "active"> & { file_count: number },
): Promise<Task[]> {
  const response = await api.post("/api/tasks/bulk", payload);
  return response.data;
}
