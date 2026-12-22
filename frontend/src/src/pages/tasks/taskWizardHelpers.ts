import axios from "axios";
import { uploadTaskFile, type TaskAnswerType, type TaskContentType, type TaskResource, type UploadFileIdentity } from "@/api/tasks";

export const answerTypes: TaskAnswerType[] = [
  "text",
  "single_choice",
  "multiple_choice",
  "file",
  "questionnaire",
  "box_annotation",
  "range_annotation",
];
export function answerTypeSupportsContent(answerType: string, contentType: string): boolean {
  if (answerType === "annotation") return ["image", "audio", "video"].includes(contentType);
  if (answerType === "box_annotation") return contentType === "image" || contentType === "video";
  if (answerType === "range_annotation") return contentType === "audio" || contentType === "video";
  return true;
}

export function answerTypesForContent(contentType: TaskContentType | string): TaskAnswerType[] {
  return answerTypes.filter((type) => answerTypeSupportsContent(type, contentType));
}
export const questionTypes = ["text", "single_choice", "multiple_choice"] as const;
export type QuestionType = (typeof questionTypes)[number];
export type QuestionDraft = {
  id: string;
  prompt: string;
  answer_type: QuestionType;
  options: string;
  referenceFile: SelectedFile | null;
  sourceResource: TaskResource | null;
};
export type SelectedFile = { id: string; file: File };
export type TaskUploadDraftEntry = UploadFileIdentity & {
  taskId: string;
  campaignId?: string;
  uploadToken: string;
  questionKey?: string;
};
export type TaskUploadDraft = { version: 1; entries: TaskUploadDraftEntry[] };

export const taskUploadDraftStorageKey = (userId: string) =>
  `annotio:task-wizard:upload-draft:v1:${userId}`;

function isTaskUploadDraft(value: unknown): value is TaskUploadDraft {
  if (typeof value !== "object" || value === null) return false;
  const draft = value as { version?: unknown; entries?: unknown };
  return (
    draft.version === 1 &&
    Array.isArray(draft.entries) &&
    draft.entries.length > 0 &&
    draft.entries.every((entry: unknown) => {
      if (typeof entry !== "object" || entry === null) return false;
      const file = entry as Record<string, unknown>;
      return (
        typeof file.taskId === "string" &&
        file.taskId.length > 0 &&
        (file.campaignId === undefined || typeof file.campaignId === "string") &&
        (file.questionKey === undefined || typeof file.questionKey === "string") &&
        typeof file.uploadToken === "string" &&
        file.uploadToken.length > 0 &&
        typeof file.name === "string" &&
        typeof file.size === "number" &&
        Number.isFinite(file.size) &&
        typeof file.lastModified === "number" &&
        Number.isFinite(file.lastModified) &&
        typeof file.type === "string"
      );
    })
  );
}

export function readTaskUploadDraft(storageKey: string): TaskUploadDraft | null {
  try {
    const stored = localStorage.getItem(storageKey);
    if (!stored) return null;
    const parsed: unknown = JSON.parse(stored);
    if (isTaskUploadDraft(parsed)) return parsed;
    console.error("Saved task upload recovery data is invalid.");
    localStorage.removeItem(storageKey);
  } catch (draftError) {
    console.error("Could not read saved task upload recovery data.", draftError);
  }
  return null;
}

export function saveTaskUploadDraft(
  storageKey: string,
  draft: TaskUploadDraft,
): void {
  localStorage.setItem(storageKey, JSON.stringify(draft));
}

export function clearTaskUploadDraft(storageKey: string): void {
  localStorage.removeItem(storageKey);
}

export function fileIdentity(file: File): UploadFileIdentity {
  return {
    name: file.name,
    size: file.size,
    lastModified: file.lastModified,
    type: file.type,
  };
}

export function matchDraftFiles(
  files: File[],
  draft: TaskUploadDraft,
): Array<{ entry: TaskUploadDraftEntry; file: File }> | null {
  if (files.length !== draft.entries.length) return null;
  const unmatchedEntries = [...draft.entries];
  const matches: Array<{ entry: TaskUploadDraftEntry; file: File }> = [];
  for (const file of files) {
    const identity = fileIdentity(file);
    const index = unmatchedEntries.findIndex(
      (entry) =>
        entry.name === identity.name &&
        entry.size === identity.size &&
        entry.lastModified === identity.lastModified &&
        entry.type === identity.type,
    );
    if (index < 0) return null;
    matches.push({ entry: unmatchedEntries[index], file });
    unmatchedEntries.splice(index, 1);
  }
  return matches;
}

export async function uploadDraftFiles(
  matches: Array<{ entry: TaskUploadDraftEntry; file: File }>,
  onProgress: (percentage: number) => void,
): Promise<void> {
  const totalBytes = matches.reduce((total, item) => total + item.file.size, 0);
  let completedBytes = 0;
  for (const { entry, file } of matches) {
    await uploadTaskFile(
      entry.taskId,
      file,
      (percentage) => {
        onProgress(
          totalBytes > 0
            ? ((completedBytes + (file.size * percentage) / 100) / totalBytes) *
            100
            : 100,
        );
      },
      entry.uploadToken,
      entry.questionKey,
    );
    completedBytes += file.size;
  }
}

export function requestErrorMessage(
  requestError: unknown,
  fallback: string,
): string {
  if (axios.isAxiosError(requestError)) {
    return (
      requestError.response?.data?.detail ||
      requestError.message ||
      fallback
    );
  }
  return requestError instanceof Error ? requestError.message : fallback;
}

export function createQuestion(): QuestionDraft {
  return {
    id: crypto.randomUUID(),
    prompt: "",
    answer_type: "text",
    options: "",
    referenceFile: null,
    sourceResource: null,
  };
}

export function parseOptions(value: string): string[] {
  return value.split("\n").map((option) => option.trim()).filter(Boolean);
}

