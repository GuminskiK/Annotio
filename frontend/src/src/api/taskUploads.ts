import axios, { type AxiosResponse } from "axios";
import { api } from "@/api/axiosClient";
import type { ResponseFile } from "./taskTypes";
import type { UploadFileIdentity, UploadResult, UploadSession, UploadTarget } from "./taskUploadTypes";
import { getFileContentType, hashPart, partHashesKey, readPartHashes, uploadKey, uploadPart, UploadPartError } from "./taskUploadHelpers";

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
  questionKey?: string,
): Promise<UploadResult> {
  return uploadResumableFile(
    file,
    { purpose: "task_resource", task_id: taskId, ...(questionKey ? { question_key: questionKey } : {}) },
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
  questionKey?: string,
): Promise<void> {
  const fingerprintKey = await uploadKey(file, {
    purpose: "task_resource",
    task_id: taskId,
    ...(questionKey ? { question_key: questionKey } : {}),
  }, uploadToken);
  const clientUploadId = localStorage.getItem(fingerprintKey);
  localStorage.removeItem(fingerprintKey);
  if (clientUploadId) {
    localStorage.removeItem(partHashesKey(clientUploadId));
  }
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
