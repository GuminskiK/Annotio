import axios, { type AxiosResponse } from "axios";
import { api } from "@/api/axiosClient";
import type { MediaAnnotationDocument } from "@/api/annotations";

export type TaskContentType =
  | "text"
  | "image"
  | "video"
  | "audio"
  | "questionnaire";
export type TaskAnswerType =
  | "text"
  | "single_choice"
  | "multiple_choice"
  | "file"
  | "questionnaire"
  | "annotation";

export type QuestionnaireQuestion = {
  id: string;
  prompt: string;
  answer_type: "text" | "single_choice" | "multiple_choice";
  options?: string[];
};

export type StoredQuestionnaireQuestion =
  | QuestionnaireQuestion
  | (Omit<QuestionnaireQuestion, "answer_type"> & { answer_type: "file" });

export type Task = {
  id: string;
  campaign_id: string;
  campaign_title?: string;
  active: boolean;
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
    questions?: StoredQuestionnaireQuestion[];
    annotation_labels?: string[];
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
    questions?: StoredQuestionnaireQuestion[];
    annotation_labels?: string[];
    [key: string]: unknown;
  };
  resource_files: {
    id: string;
    original_name: string;
    content_type: string | null;
    url: string;
  }[];
  draft_data_json?: {
    answer?: string | string[];
    answers?: Record<string, string | string[]>;
    annotation?: MediaAnnotationDocument;
  } | null;
  draft_updated_at?: string | null;
  result_data_json?: {
    answer?: string | string[];
    answers?: Record<string, string | string[]>;
    annotation?: MediaAnnotationDocument;
  } | null;
  result_files: ResponseFile[];
};

export type Assignment = { id: string; expires_at: string };
export type ResponseFile = {
  id: string;
  question_key: string;
  original_name: string;
  content_type: string;
  size_bytes: number;
  url: string;
};

type UploadSession = {
  id: string;
  status: "pending" | "completed" | "aborted";
  part_size_bytes: number;
  uploaded_parts: number[];
  file_id: string | null;
};

type UploadResult = {
  file_id: string;
  original_name: string;
  content_type: string;
  size_bytes: number;
};

export type TaskResource = {
  id: string;
  original_name: string;
  content_type: string | null;
  size_bytes: number | null;
};

type UploadTarget =
  | { purpose: "task_resource"; task_id: string }
  | {
      purpose: "assignment_response";
      assignment_id: string;
      question_key: string;
    };

export type UploadFileIdentity = {
  name: string;
  size: number;
  lastModified: number;
  type: string;
};

async function uploadKey(
  file: UploadFileIdentity,
  target: UploadTarget,
  uploadToken?: string,
): Promise<string> {
  const identity = JSON.stringify([
    target,
    file.name,
    file.size,
    file.lastModified,
    file.type,
    ...(uploadToken ? [uploadToken] : []),
  ]);
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(identity),
  );
  const fingerprint = Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  return `annotio:upload:v1:${fingerprint}`;
}

const partHashesKey = (clientUploadId: string) =>
  `annotio:upload:parts:v1:${clientUploadId}`;

function readPartHashes(clientUploadId: string): Record<string, string> {
  const stored = localStorage.getItem(partHashesKey(clientUploadId));
  return stored ? (JSON.parse(stored) as Record<string, string>) : {};
}

async function hashPart(blob: Blob): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

function getFileContentType(file: File): string {
  if (file.type) return file.type;
  const extension = file.name.split(".").pop()?.toLowerCase();
  const contentTypes: Record<string, string> = {
    aac: "audio/aac",
    flac: "audio/flac",
    gif: "image/gif",
    jpeg: "image/jpeg",
    jpg: "image/jpeg",
    m4a: "audio/mp4",
    mp3: "audio/mpeg",
    mp4: "video/mp4",
    pdf: "application/pdf",
    png: "image/png",
    wav: "audio/wav",
    webm: "video/webm",
    webp: "image/webp",
  };
  return contentTypes[extension || ""] || "application/octet-stream";
}

class UploadPartError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

function uploadPart(url: string, blob: Blob, onProgress: (loaded: number) => void) {
  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new UploadPartError(`Part upload failed with status ${xhr.status}`, xhr.status));
    };
    xhr.onerror = () => reject(new UploadPartError("Part upload failed due to a network error", 0));
    xhr.onabort = () => reject(new Error("Part upload was canceled"));
    xhr.send(blob);
  });
}

async function uploadResumableFile(
  file: File,
  target: UploadTarget,
  onProgress: (percentage: number) => void = () => {},
  restarted = false,
  preserveCompleted = false,
  uploadToken?: string,
): Promise<UploadResult> {
  if (file.size < 1) throw new Error("Empty files cannot be uploaded.");

  const fingerprintKey = await uploadKey(file, target, uploadToken);
  const contentType = getFileContentType(file);
  const clientUploadId =
    localStorage.getItem(fingerprintKey) || crypto.randomUUID();
  localStorage.setItem(fingerprintKey, clientUploadId);

  let response: AxiosResponse<UploadSession>;
  try {
    response = await api.post<UploadSession>("/api/uploads", {
      client_upload_id: clientUploadId,
      ...target,
      original_name: file.name,
      content_type: contentType,
      size_bytes: file.size,
    });
  } catch (error) {
    if (axios.isAxiosError(error) && error.response?.status === 410 && !restarted) {
      localStorage.removeItem(fingerprintKey);
      localStorage.removeItem(partHashesKey(clientUploadId));
      return uploadResumableFile(
        file,
        target,
        onProgress,
        true,
        preserveCompleted,
        uploadToken,
      );
    }
    throw error;
  }
  const upload = response.data;
  const cleanup = () => {
    localStorage.removeItem(fingerprintKey);
    localStorage.removeItem(partHashesKey(clientUploadId));
  };
  if (upload.status === "completed" && upload.file_id) {
    if (!preserveCompleted) cleanup();
    onProgress(100);
    return {
      file_id: upload.file_id,
      original_name: file.name,
      content_type: contentType,
      size_bytes: file.size,
    };
  }

  const partCount = Math.ceil(file.size / upload.part_size_bytes);
  const existingParts = new Set(upload.uploaded_parts);
  const hashes = readPartHashes(clientUploadId);
  const pendingParts: number[] = [];
  let uploadedBytes = 0;

  for (let partNumber = 1; partNumber <= partCount; partNumber += 1) {
    const start = (partNumber - 1) * upload.part_size_bytes;
    const end = Math.min(start + upload.part_size_bytes, file.size);
    const part = file.slice(start, end);
    const hash = existingParts.has(partNumber)
      ? await hashPart(part)
      : undefined;
    if (hash && hashes[String(partNumber)] === hash) {
      uploadedBytes += part.size;
    } else {
      pendingParts.push(partNumber);
    }
  }
  onProgress((uploadedBytes / file.size) * 100);

  const pendingLoaded = new Map<number, number>();
  const updateProgress = () => {
    const pendingBytes = Array.from(pendingLoaded.values()).reduce(
      (sum, current) => sum + current,
      0,
    );
    onProgress(Math.min(100, ((uploadedBytes + pendingBytes) / file.size) * 100));
  };
  for (let offset = 0; offset < pendingParts.length; offset += 4) {
    const batch = pendingParts.slice(offset, offset + 4);
    const prepared = await Promise.all(
      batch.map(async (partNumber) => {
        const start = (partNumber - 1) * upload.part_size_bytes;
        const part = file.slice(start, Math.min(start + upload.part_size_bytes, file.size));
        const hash = await hashPart(part);
        return { partNumber, part, hash };
      }),
    );
    const urlsResponse = await api.post<{ parts: { part_number: number; url: string }[] }>(
      `/api/uploads/${upload.id}/part-urls`,
      { part_numbers: batch },
    );
    const urls = new Map(urlsResponse.data.parts.map((entry) => [entry.part_number, entry.url]));
    const results = await Promise.allSettled(
      prepared.map(async ({ partNumber, part, hash }) => {
        let url = urls.get(partNumber);
        if (!url) throw new Error("The server did not return a URL for an upload part.");
        for (let attempt = 0; ; attempt += 1) {
          pendingLoaded.set(partNumber, 0);
          updateProgress();
          try {
            await uploadPart(url, part, (loaded) => {
              pendingLoaded.set(partNumber, loaded);
              updateProgress();
            });
            break;
          } catch (error) {
            if (
              attempt >= 1 ||
              !(error instanceof UploadPartError) ||
              (error.status !== 0 && error.status !== 403 && error.status < 500)
            ) {
              throw error;
            }
            const refreshed = await api.post<{ parts: { part_number: number; url: string }[] }>(
              `/api/uploads/${upload.id}/part-urls`,
              { part_numbers: [partNumber] },
            );
            url = refreshed.data.parts.find((entry) => entry.part_number === partNumber)?.url;
            if (!url) throw new Error("The server did not return a URL for an upload part.");
          }
        }
        hashes[String(partNumber)] = hash;
        localStorage.setItem(partHashesKey(clientUploadId), JSON.stringify(hashes));
        pendingLoaded.set(partNumber, part.size);
        updateProgress();
      }),
    );
    const failed = results.find(
      (result): result is PromiseRejectedResult => result.status === "rejected",
    );
    if (failed) {
      throw failed.reason instanceof Error
        ? failed.reason
        : new Error("A multipart upload part failed.");
    }
  }

  const completed = await api.post<UploadResult>(
    `/api/uploads/${upload.id}/complete`,
  );
  if (!preserveCompleted) cleanup();
  onProgress(100);
  return completed.data;
}

export async function uploadTaskFile(
  taskId: string,
  file: File,
  onProgress?: (percentage: number) => void,
  uploadToken?: string,
): Promise<UploadResult> {
  return uploadResumableFile(
    file,
    { purpose: "task_resource", task_id: taskId },
    onProgress,
    false,
    true,
    uploadToken,
  );
}

export async function clearTaskFileUploadState(
  taskId: string,
  file: UploadFileIdentity,
  uploadToken?: string,
): Promise<void> {
  const fingerprintKey = await uploadKey(file, {
    purpose: "task_resource",
    task_id: taskId,
  }, uploadToken);
  const clientUploadId = localStorage.getItem(fingerprintKey);
  localStorage.removeItem(fingerprintKey);
  if (clientUploadId) {
    localStorage.removeItem(partHashesKey(clientUploadId));
  }
}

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

export async function uploadAssignmentResponseFile(
  assignmentId: string,
  questionKey: string,
  file: File,
  onProgress?: (percentage: number) => void,
): Promise<ResponseFile> {
  const uploaded = await uploadResumableFile(
    file,
    {
      purpose: "assignment_response",
      assignment_id: assignmentId,
      question_key: questionKey,
    },
    onProgress,
  );
  return {
    id: uploaded.file_id,
    question_key: questionKey,
    original_name: uploaded.original_name,
    content_type: uploaded.content_type,
    size_bytes: uploaded.size_bytes,
    url: `/api/task_assignments/${assignmentId}/response-files/${uploaded.file_id}`,
  };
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

export type ExportJob = {
  id: string;
  task_id: string | null;
  campaign_id: string | null;
  new_only: boolean;
  status: "QUEUED" | "PROCESSING" | "READY" | "DOWNLOADED" | "FAILED" | "EXPIRED";
  progress_percentage: number;
  size_bytes: number | null;
  created_at: string;
  expires_at: string | null;
  downloaded_at: string | null;
  error_message: string | null;
};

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
