import { useEffect, useState } from "react";
import type React from "react";
import axios from "axios";
import { useNavigate, useSearchParams } from "react-router-dom";
import { getCampaign, getMyCampaigns, type Campaign } from "@/api/campaigns";
import { useAuth } from "@/context/AuthContext";
import {
  createBulkTasks,
  createTask,
  clearTaskFileUploadState,
  deactivateTask,
  deleteTask,
  getTask,
  getTaskResources,
  uploadTaskFile,
  type TaskAnswerType,
  type TaskContentType,
  type TaskResource,
  type UploadFileIdentity,
} from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const answerTypes: TaskAnswerType[] = [
  "text",
  "single_choice",
  "multiple_choice",
  "file",
  "questionnaire",
  "annotation",
];
const questionTypes = ["text", "single_choice", "multiple_choice"] as const;
type QuestionType = (typeof questionTypes)[number];
type QuestionDraft = {
  id: string;
  prompt: string;
  answer_type: QuestionType | "file";
  options: string;
};
type SelectedFile = { id: string; file: File };
type TaskUploadDraftEntry = UploadFileIdentity & {
  taskId: string;
  campaignId?: string;
  uploadToken: string;
};
type TaskUploadDraft = { version: 1; entries: TaskUploadDraftEntry[] };

const taskUploadDraftStorageKey = (userId: string) =>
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

function readTaskUploadDraft(storageKey: string): TaskUploadDraft | null {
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

function saveTaskUploadDraft(
  storageKey: string,
  draft: TaskUploadDraft,
): void {
  localStorage.setItem(storageKey, JSON.stringify(draft));
}

function clearTaskUploadDraft(storageKey: string): void {
  localStorage.removeItem(storageKey);
}

function fileIdentity(file: File): UploadFileIdentity {
  return {
    name: file.name,
    size: file.size,
    lastModified: file.lastModified,
    type: file.type,
  };
}

function matchDraftFiles(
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

async function uploadDraftFiles(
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
    );
    completedBytes += file.size;
  }
}

function requestErrorMessage(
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

function createQuestion(): QuestionDraft {
  return {
    id: crypto.randomUUID(),
    prompt: "",
    answer_type: "text",
    options: "",
  };
}

function parseOptions(value: string): string[] {
  return value.split("\n").map((option) => option.trim()).filter(Boolean);
}

export default function TaskWizard() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { user } = useAuth();
  const draftStorageKey = user?.id ? taskUploadDraftStorageKey(user.id) : null;
  const sourceTaskId = searchParams.get("source_task_id");
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [files, setFiles] = useState<SelectedFile[]>([]);
  const [sourceResources, setSourceResources] = useState<TaskResource[]>([]);
  const [sourceExtraData, setSourceExtraData] = useState<Record<string, unknown>>({});
  const [sourceLoading, setSourceLoading] = useState(Boolean(sourceTaskId));
  const [questions, setQuestions] = useState<QuestionDraft[]>([createQuestion()]);
  const [bulkMode, setBulkMode] = useState(false);
  const [questionnaireLock, setQuestionnaireLock] = useState<
    "content" | "response" | null
  >(null);
  const [unlimitedWorkerAssignments, setUnlimitedWorkerAssignments] = useState(false);
  const [error, setError] = useState("");
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadDraft, setUploadDraft] = useState<TaskUploadDraft | null>(() =>
    draftStorageKey ? readTaskUploadDraft(draftStorageKey) : null,
  );
  const [resumeFiles, setResumeFiles] = useState<File[]>([]);
  const [resumeError, setResumeError] = useState("");
  const [resumeProgress, setResumeProgress] = useState<number | null>(null);
  const [resuming, setResuming] = useState(false);
  const [form, setForm] = useState({
    campaign_id: searchParams.get("campaign_id") || "",
    reward: "",
    time_limit_minutes: "30",
    required_assignments: "1",
    max_assignments_per_worker: "1",
    task_content_type: "text",
    task_answer_type: "text",
    instruction: "",
    options: "",
  });

  useEffect(() => {
    getMyCampaigns()
      .then((items) =>
        setCampaigns(
          items.filter(
            (campaign) =>
              campaign.status === "draft" || campaign.status === "paused",
          ),
        ),
      )
      .catch(() => setError("Could not load campaigns."));
  }, []);

  useEffect(() => {
    setUploadDraft(
      draftStorageKey ? readTaskUploadDraft(draftStorageKey) : null,
    );
  }, [draftStorageKey]);

  useEffect(() => {
    if (!sourceTaskId) return;
    let active = true;
    setSourceLoading(true);
    Promise.all([getTask(sourceTaskId), getTaskResources(sourceTaskId)])
      .then(([sourceTask, resources]) => {
        if (!active) return;
        const extraData = Object.fromEntries(
          Object.entries(sourceTask.data_json).filter(
            ([key]) =>
              !["instruction", "options", "questions", "annotation_labels"].includes(key),
          ),
        );
        const sourceQuestions = sourceTask.data_json.questions || [];
        const sourceChoiceOptions = Array.isArray(sourceTask.data_json.options)
          ? sourceTask.data_json.options.join("\n")
          : "";
        const sourceQuestionnaire =
          sourceTask.task_answer_type === "questionnaire";
        setSourceResources(resources);
        setSourceExtraData(extraData);
        setForm((current) => ({
          ...current,
          campaign_id:
            searchParams.get("campaign_id") || sourceTask.campaign_id,
          reward: sourceTask.reward,
          time_limit_minutes: String(sourceTask.time_limit_minutes),
          required_assignments: String(sourceTask.required_assignments),
          max_assignments_per_worker: String(
            sourceTask.max_assignments_per_worker ?? 1,
          ),
          task_content_type: sourceTask.task_content_type,
          task_answer_type: sourceTask.task_answer_type,
          instruction: String(sourceTask.data_json.instruction || ""),
          options:
            sourceTask.task_answer_type === "annotation"
              ? (sourceTask.data_json.annotation_labels || []).join("\n")
              : sourceChoiceOptions,
        }));
        setQuestions(
          sourceQuestionnaire && sourceQuestions.length > 0
            ? sourceQuestions.map((question) => ({
                id: crypto.randomUUID(),
                prompt: question.prompt,
                answer_type: question.answer_type,
                options: question.options?.join("\n") || "",
              }))
            : [createQuestion()],
        );
        setUnlimitedWorkerAssignments(
          sourceTask.max_assignments_per_worker === null,
        );
        setBulkMode(false);
        setQuestionnaireLock(
          sourceQuestionnaire ? "content" : null,
        );
      })
      .catch(() => {
        if (active) setError("Could not load the source task for copying.");
      })
      .finally(() => {
        if (active) setSourceLoading(false);
      });
    return () => {
      active = false;
    };
  }, [sourceTaskId, searchParams]);

  const update = (key: string, value: string) =>
    setForm((current) => ({ ...current, [key]: value }));
  const discardCreatedTask = async (
    taskId: string,
    campaignId?: string,
  ) => {
    const task = campaignId ? null : await getTask(taskId);
    const targetCampaignId = campaignId || task?.campaign_id;
    if (!targetCampaignId) {
      throw new Error("Could not identify the task's campaign.");
    }
    let campaign = campaigns.find((item) => item.id === targetCampaignId);
    if (!campaign) campaign = await getCampaign(targetCampaignId);
    if (campaign?.status === "draft") {
      await deleteTask(taskId);
      return;
    }
    if (campaign?.status === "paused") {
      await deactivateTask(taskId);
      return;
    }
    throw new Error("Tasks can only be removed from a draft or ended while paused.");
  };
  const isQuestionnaire = form.task_answer_type === "questionnaire";
  const isMedia =
    form.task_content_type !== "text" &&
    form.task_content_type !== "questionnaire";
  const isChoiceAnswer =
    form.task_answer_type === "single_choice" ||
    form.task_answer_type === "multiple_choice";

  const changeContentType = (value: string) => {
    const contentType = value as TaskContentType;
    setForm((current) => ({
      ...current,
      task_content_type: contentType,
      task_answer_type:
        contentType === "questionnaire"
          ? "questionnaire"
          : current.task_answer_type === "questionnaire"
            ? "text"
            : current.task_answer_type,
    }));
    setFiles([]);
    setBulkMode(false);
    setQuestionnaireLock(contentType === "questionnaire" ? "content" : null);
  };

  const changeAnswerType = (value: string) => {
    const answerType = value as TaskAnswerType;
    setForm((current) => ({
      ...current,
      task_answer_type: answerType,
      task_content_type:
        answerType === "questionnaire"
          ? "questionnaire"
          : current.task_content_type === "questionnaire"
            ? "text"
            : current.task_content_type,
    }));
    if (answerType === "questionnaire" || isQuestionnaire) {
      setFiles([]);
      setBulkMode(false);
    }
    setQuestionnaireLock(
      answerType === "questionnaire" ? "response" : null,
    );
  };

  const updateQuestion = (id: string, key: keyof QuestionDraft, value: string) =>
    setQuestions((current) =>
      current.map((question) =>
        question.id === id ? { ...question, [key]: value } : question,
      ),
    );

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setUploadProgress(null);
    try {
      if (bulkMode && form.task_answer_type === "questionnaire") {
        setError("Bulk file uploads do not support questionnaire responses yet.");
        return;
      }
      if (sourceTaskId && sourceLoading) {
        setError("Wait for the source task to finish loading.");
        return;
      }
      if (
        form.task_answer_type === "annotation" &&
        form.task_content_type === "text"
      ) {
        setError("Annotation tasks require image, audio, or video content.");
        return;
      }
      if (
        form.task_answer_type === "annotation" &&
        parseOptions(form.options).length === 0
      ) {
        setError("Add at least one annotation label.");
        return;
      }
      if (bulkMode && files.length === 0) {
        setError("Select at least one file to create a task series.");
        return;
      }
      if (
        isMedia &&
        files.length === 0 &&
        sourceResources.length === 0
      ) {
        setError("Select at least one input file.");
        return;
      }
      if (
        isQuestionnaire &&
        files.length + sourceResources.length > 1
      ) {
        setError("Questionnaires can have at most one reference image or video.");
        return;
      }
      if (
        isQuestionnaire &&
        questions.some((question) => !question.prompt.trim())
      ) {
        setError("Enter text for every questionnaire question.");
        return;
      }
      if (files.length > 0 && !draftStorageKey) {
        setError("Could not identify your account to save upload recovery data.");
        return;
      }

      const taskType = form.task_answer_type as TaskAnswerType;
      const taskData = {
        ...sourceExtraData,
        ...(!isQuestionnaire ? { instruction: form.instruction } : {}),
        options: isChoiceAnswer ? parseOptions(form.options) : [],
        ...(taskType === "questionnaire"
          ? {
              questions: questions.map((question) => ({
                id: question.id,
                prompt: question.prompt.trim(),
                answer_type: question.answer_type,
                ...(question.answer_type === "single_choice" ||
                question.answer_type === "multiple_choice"
                  ? { options: parseOptions(question.options) }
                  : {}),
              })),
            }
          : {}),
        ...(taskType === "annotation"
          ? { annotation_labels: parseOptions(form.options) }
          : {}),
      };
      const common = {
        campaign_id: form.campaign_id,
        reward: form.reward,
        time_limit_minutes: Number(form.time_limit_minutes),
        required_assignments: Number(form.required_assignments),
        max_assignments_per_worker: unlimitedWorkerAssignments
          ? null
          : Number(form.max_assignments_per_worker),
        task_content_type: form.task_content_type as TaskContentType,
        task_answer_type: taskType,
      };

      setUploading(true);
      const tasks = bulkMode
        ? await createBulkTasks({
            ...common,
            data_json: taskData,
            file_count: files.length,
          })
        : [
            await createTask({
              ...common,
              ...(sourceTaskId ? { source_task_id: sourceTaskId } : {}),
              data_json: taskData,
            }),
          ];

      if (files.length > 0) {
        if (bulkMode && tasks.length !== files.length) {
          const cleanupResults = await Promise.allSettled(
            tasks.map((task) => discardCreatedTask(task.id)),
          );
          if (cleanupResults.some((result) => result.status === "rejected")) {
            throw new Error(
              "The created tasks did not match the selected files, and some tasks could not be removed.",
            );
          }
          throw new Error(
            "The number of created tasks did not match the selected files. The created tasks were removed; please try again.",
          );
        }
        const draft: TaskUploadDraft = {
          version: 1,
          entries: files.map((selectedFile, index) => ({
            taskId: bulkMode ? tasks[index].id : tasks[0].id,
            campaignId: form.campaign_id,
            uploadToken: selectedFile.id,
            ...fileIdentity(selectedFile.file),
          })),
        };
        try {
          if (!draftStorageKey) {
            throw new Error("Could not identify your account to save upload recovery data.");
          }
          saveTaskUploadDraft(draftStorageKey, draft);
        } catch (storageError) {
          const cleanupResults = await Promise.allSettled(
            [...new Set(tasks.map((task) => task.id))].map((taskId) =>
              discardCreatedTask(taskId),
            ),
          );
          if (cleanupResults.some((result) => result.status === "rejected")) {
            throw new Error(
              "Could not save upload recovery data, and some created tasks could not be removed.",
            );
          }
          console.error("Could not save task upload recovery data.", storageError);
          throw new Error(
            "Could not save upload recovery data. The newly created tasks were removed; please try again.",
          );
        }

        try {
          await uploadDraftFiles(
            draft.entries.map((entry, index) => ({
              entry,
              file: files[index].file,
            })),
            setUploadProgress,
          );
        } catch (uploadError) {
          setUploadDraft(draft);
          setResumeFiles([]);
          setResumeError(
            "The upload was interrupted. Select the same files to resume without creating another task.",
          );
          throw uploadError;
        }

        try {
          if (!draftStorageKey) {
            throw new Error(
              "Could not identify your account to clear upload recovery data.",
            );
          }
          clearTaskUploadDraft(draftStorageKey);
        } catch (storageError) {
          setUploadDraft(draft);
          setResumeFiles([]);
          setResumeError(
            "The upload completed, but its recovery record could not be cleared. Resume once to safely finish cleanup.",
          );
          throw storageError;
        }
        const cleanupResults = await Promise.allSettled(
          draft.entries.map((entry) =>
            clearTaskFileUploadState(entry.taskId, entry, entry.uploadToken),
          ),
        );
        cleanupResults.forEach((result) => {
          if (result.status === "rejected") {
            console.error("Could not clear completed task upload state.", result.reason);
          }
        });
      }
      navigate("/tasks");
    } catch (requestError: unknown) {
      setError(requestErrorMessage(requestError, "Could not create the task."));
    } finally {
      setUploading(false);
    }
  };

  const matchingResumeFiles = uploadDraft
    ? matchDraftFiles(resumeFiles, uploadDraft)
    : null;

  const resumeUpload = async () => {
    if (!draftStorageKey || !uploadDraft || !matchingResumeFiles) return;
    setResuming(true);
    setResumeError("");
    setResumeProgress(0);
    try {
      await uploadDraftFiles(matchingResumeFiles, setResumeProgress);
      clearTaskUploadDraft(draftStorageKey);
      const cleanupResults = await Promise.allSettled(
        uploadDraft.entries.map((entry) =>
          clearTaskFileUploadState(entry.taskId, entry, entry.uploadToken),
        ),
      );
      cleanupResults.forEach((result) => {
        if (result.status === "rejected") {
          console.error("Could not clear completed task upload state.", result.reason);
        }
      });
      setUploadDraft(null);
      navigate("/tasks");
    } catch (resumeError) {
      setResumeError(
        requestErrorMessage(resumeError, "Could not resume the file upload."),
      );
    } finally {
      setResuming(false);
    }
  };

  const discardUploadDraft = async () => {
    if (!draftStorageKey || !uploadDraft) {
      return;
    }
    const taskCount = new Set(uploadDraft.entries.map((entry) => entry.taskId)).size;
    const taskLabel = taskCount === 1 ? "task" : "tasks";
    if (
      !window.confirm(
        `Stop ${taskCount} incomplete ${taskLabel}? Draft tasks will be deleted; paused-campaign tasks will be ended. Uploaded file sessions will be aborted.`,
      )
    ) {
      return;
    }
    setResuming(true);
    setResumeError("");
    try {
      const taskIds = [...new Set(uploadDraft.entries.map((entry) => entry.taskId))];
      const deletionResults = await Promise.allSettled(
        taskIds.map(async (taskId) => {
          try {
            const campaignId = uploadDraft.entries.find(
              (entry) => entry.taskId === taskId,
            )?.campaignId;
            await discardCreatedTask(taskId, campaignId);
          } catch (deletionError) {
            if (
              axios.isAxiosError(deletionError) &&
              deletionError.response?.status === 404
            ) {
              return taskId;
            }
            throw deletionError;
          }
          return taskId;
        }),
      );
      const deletedTaskIds = new Set(
        deletionResults.flatMap((result) =>
          result.status === "fulfilled" ? [result.value] : [],
        ),
      );
      const deletedEntries = uploadDraft.entries.filter((entry) =>
        deletedTaskIds.has(entry.taskId),
      );
      const cleanupResults = await Promise.allSettled(
        deletedEntries.map((entry) =>
          clearTaskFileUploadState(entry.taskId, entry, entry.uploadToken),
        ),
      );
      cleanupResults.forEach((result) => {
        if (result.status === "rejected") {
          console.error("Could not clear discarded task upload state.", result.reason);
        }
      });

      const remainingEntries = uploadDraft.entries.filter(
        (entry) => !deletedTaskIds.has(entry.taskId),
      );
      if (remainingEntries.length > 0) {
        const remainingDraft: TaskUploadDraft = {
          version: 1,
          entries: remainingEntries,
        };
        saveTaskUploadDraft(draftStorageKey, remainingDraft);
        setUploadDraft(remainingDraft);
        setResumeFiles([]);
        setResumeError(
          "Some incomplete tasks could not be deleted. You can retry deleting them or resume their uploads.",
        );
        return;
      }

      clearTaskUploadDraft(draftStorageKey);
      setUploadDraft(null);
      navigate("/tasks");
    } catch (discardError) {
      setResumeError(
        requestErrorMessage(discardError, "Could not delete the incomplete task."),
      );
    } finally {
      setResuming(false);
    }
  };

  const recoveryTaskCount = uploadDraft
    ? new Set(uploadDraft.entries.map((entry) => entry.taskId)).size
    : 0;

  if (uploadDraft) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-background p-4">
        <Card className="w-full max-w-3xl">
          <CardHeader>
            <CardTitle className="text-lg font-semibold">
              Resume interrupted upload
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-5">
            <p className="text-sm text-muted-foreground">
              {recoveryTaskCount === 1
                ? "The task was already created."
                : `${recoveryTaskCount} tasks were already created.`}{" "}
              Select the same files again to continue uploading; this will not
              create duplicate tasks.
            </p>
            <div className="space-y-2">
              <Label>Files to upload</Label>
              <ul className="list-inside list-disc text-sm">
                {uploadDraft.entries.map((entry, index) => (
                  <li key={`${entry.taskId}-${index}`}>
                    {entry.name} · {(entry.size / (1024 * 1024)).toFixed(1)} MB
                  </li>
                ))}
              </ul>
              <Input
                type="file"
                accept="image/*,audio/*,video/*"
                multiple
                disabled={resuming}
                onChange={(event) => {
                  setResumeFiles(Array.from(event.currentTarget.files || []));
                  setResumeError("");
                  setResumeProgress(null);
                  event.currentTarget.value = "";
                }}
              />
              <p className="text-xs text-muted-foreground">
                If files have identical names, sizes, and modification times,
                select them in their original order.
              </p>
              {resumeFiles.length > 0 && (
                <ul className="list-inside list-disc text-xs text-muted-foreground">
                  {resumeFiles.map((file, index) => (
                    <li key={`${file.name}-${index}`}>{file.name}</li>
                  ))}
                </ul>
              )}
              {resumeFiles.length > 0 && !matchingResumeFiles && (
                <p className="text-sm text-destructive">
                  The selected files do not match the saved upload. Choose the same
                  files, including their original names.
                </p>
              )}
            </div>
            {resumeProgress !== null && (
              <div className="space-y-1">
                <progress
                  className="w-full"
                  max={100}
                  value={resumeProgress}
                  aria-label="Upload recovery progress"
                />
                <p className="text-xs text-muted-foreground">
                  Resuming upload: {Math.round(resumeProgress)}%
                </p>
              </div>
            )}
            {resumeError && (
              <p className="text-sm text-destructive">{resumeError}</p>
            )}
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="destructive"
                disabled={resuming}
                onClick={discardUploadDraft}
              >
                Stop incomplete {recoveryTaskCount === 1 ? "task" : "tasks"}
              </Button>
              <Button
                type="button"
                disabled={resuming || !matchingResumeFiles}
                onClick={resumeUpload}
              >
                {resuming ? "Resuming..." : "Resume upload"}
              </Button>
            </div>
          </CardContent>
        </Card>
      </main>
    );
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-3xl">
        <CardHeader>
          <CardTitle className="text-lg font-semibold">
            Task wizard
          </CardTitle>
        </CardHeader>
        <CardContent>
          <form className="space-y-5" onSubmit={submit}>
            <div>
              <Label className="mb-2">Campaign</Label>
              <select
                className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                value={form.campaign_id}
                onChange={(event) => update("campaign_id", event.target.value)}
                required
              >
                <option value="">Select a campaign</option>
                {campaigns.map((campaign) => (
                  <option key={campaign.id} value={campaign.id}>
                    {campaign.title}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label className="mb-2">Input content type</Label>
                <select
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                  value={form.task_content_type}
                  disabled={questionnaireLock === "response" || uploading}
                  onChange={(event) => changeContentType(event.target.value)}
                >
                  <option value="text">Text</option>
                  <option value="image">Image</option>
                  <option value="video">Video</option>
                  <option value="audio">Audio</option>
                  <option value="questionnaire">Questionnaire</option>
                </select>
              </div>
              <div>
                <Label className="mb-2">Response type</Label>
                <select
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                  value={form.task_answer_type}
                  disabled={questionnaireLock === "content" || uploading}
                  onChange={(event) => changeAnswerType(event.target.value)}
                >
                  {answerTypes.map((type) => (
                    <option key={type} value={type}>
                      {type.replace(/_/g, " ")}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label className="mb-2">Reward per submission</Label>
                <Input
                  type="number"
                  min="0"
                  step="0.01"
                  value={form.reward}
                  onChange={(event) => update("reward", event.target.value)}
                  required
                />
              </div>
              <div>
                <Label className="mb-2">Time limit (min)</Label>
                <Input
                  type="number"
                  min="1"
                  value={form.time_limit_minutes}
                  onChange={(event) => update("time_limit_minutes", event.target.value)}
                  required
                />
              </div>
              <div>
                <Label className="mb-2">Required submissions</Label>
                <Input
                  type="number"
                  min="1"
                  value={form.required_assignments}
                  onChange={(event) => update("required_assignments", event.target.value)}
                  required
                />
              </div>
              <div>
                <Label className="mb-2">Submissions per person</Label>
                <Input
                  type="number"
                  min="1"
                  value={form.max_assignments_per_worker}
                  onChange={(event) =>
                    update("max_assignments_per_worker", event.target.value)
                  }
                  disabled={unlimitedWorkerAssignments}
                  required={!unlimitedWorkerAssignments}
                />
                <label className="mt-2 flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={unlimitedWorkerAssignments}
                    onChange={(event) =>
                      setUnlimitedWorkerAssignments(event.target.checked)
                    }
                  />
                  Unlimited
                </label>
              </div>
            </div>

            {!isQuestionnaire && (
              <div>
                <Label className="mb-2">Instructions / question</Label>
                <textarea
                  className="min-h-28 w-full rounded-md border bg-background px-3 py-2 text-sm"
                  value={form.instruction}
                  onChange={(event) => update("instruction", event.target.value)}
                  required
                />
              </div>
            )}

            {isChoiceAnswer && (
              <div>
                <Label className="mb-2">Response options, one per line</Label>
                <textarea
                  className="min-h-24 w-full rounded-md border bg-background px-3 py-2 text-sm"
                  value={form.options}
                  onChange={(event) => update("options", event.target.value)}
                  required
                />
              </div>
            )}

            {form.task_answer_type === "annotation" && (
              <div>
                <Label className="mb-2">Annotation labels, one per line</Label>
                <textarea
                  className="min-h-24 w-full rounded-md border bg-background px-3 py-2 text-sm"
                  value={form.options}
                  onChange={(event) => update("options", event.target.value)}
                  placeholder={"Object\nPerson\nVehicle"}
                  required
                />
                <p className="mt-1 text-xs text-muted-foreground">
                  Annotators use these labels for image regions, audio/video segments, and video tracks.
                </p>
              </div>
            )}

            {form.task_answer_type === "questionnaire" && (
              <section className="space-y-4 rounded-lg border p-4">
                <div className="space-y-2">
                  <Label>Reference image or video (optional)</Label>
                  <Input
                    type="file"
                    accept="image/*,video/*"
                    disabled={uploading}
                    onChange={(event) => {
                      const file = event.currentTarget.files?.[0];
                      setFiles(
                        file
                          ? [{ id: crypto.randomUUID(), file }]
                          : [],
                      );
                      event.currentTarget.value = "";
                    }}
                  />
                  {files.map(({ id, file }) => (
                    <div
                      key={id}
                      className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm"
                    >
                      <span className="min-w-0 truncate">
                        {file.name} · {(file.size / (1024 * 1024)).toFixed(1)} MB
                      </span>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={uploading}
                        onClick={() => setFiles([])}
                      >
                        Remove
                      </Button>
                    </div>
                  ))}
                </div>
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-medium">Question and response blocks</h2>
                  <Button type="button" variant="outline" disabled={uploading} onClick={() => setQuestions((items) => [...items, createQuestion()])}>
                    Add question
                  </Button>
                </div>
                {questions.map((question, index) => (
                  <div key={question.id} className="space-y-3 rounded-md bg-muted/40 p-3">
                    <div className="flex items-center justify-between">
                      <Label>Question {index + 1}</Label>
                      {questions.length > 1 && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          disabled={uploading}
                          onClick={() => setQuestions((items) => items.filter((item) => item.id !== question.id))}
                        >
                          Remove
                        </Button>
                      )}
                    </div>
                    <Input
                      value={question.prompt}
                      placeholder="Question text"
                      onChange={(event) => updateQuestion(question.id, "prompt", event.target.value)}
                      required
                    />
                    <select
                      className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                      value={question.answer_type}
                      onChange={(event) => updateQuestion(question.id, "answer_type", event.target.value)}
                    >
                      {question.answer_type === "file" && (
                        <option value="file" disabled>
                          file (legacy; unsupported)
                        </option>
                      )}
                      {questionTypes.map((type) => <option key={type} value={type}>{type}</option>)}
                    </select>
                    {(question.answer_type === "single_choice" || question.answer_type === "multiple_choice") && (
                      <textarea
                        className="min-h-20 w-full rounded-md border bg-background px-3 py-2 text-sm"
                        value={question.options}
                        placeholder="Response options, one per line"
                        onChange={(event) => updateQuestion(question.id, "options", event.target.value)}
                        required
                      />
                    )}
                  </div>
                ))}
              </section>
            )}

            {isMedia && (
              <section className="space-y-3 rounded-lg border p-4">
                <Label>Input files</Label>
                {sourceResources.length > 0 && (
                  <div className="space-y-1 text-sm text-muted-foreground">
                    <p>Source files will be attached to the copied task:</p>
                    <ul className="list-inside list-disc">
                      {sourceResources.map((resource) => (
                        <li key={resource.id}>{resource.original_name}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <Input
                  type="file"
                  accept={`${form.task_content_type}/*`}
                  multiple
                  disabled={uploading}
                  onChange={(event) => {
                    const selected = Array.from(event.currentTarget.files || []);
                    setFiles((current) => [
                      ...current,
                      ...selected.map((file) => ({
                        id: crypto.randomUUID(),
                        file,
                      })),
                    ]);
                    event.currentTarget.value = "";
                  }}
                />
                {files.map(({ id, file }) => (
                  <div
                    key={id}
                    className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm"
                  >
                    <span className="min-w-0 truncate">
                      {file.name} · {(file.size / (1024 * 1024)).toFixed(1)} MB
                    </span>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      disabled={uploading}
                      onClick={() =>
                        setFiles((current) =>
                          current.filter((selectedFile) => selectedFile.id !== id),
                        )
                      }
                    >
                      Remove
                    </Button>
                  </div>
                ))}
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={bulkMode}
                    disabled={uploading || Boolean(sourceTaskId)}
                    onChange={(event) => setBulkMode(event.target.checked)}
                  />
                  Create a separate task for each file
                </label>
              </section>
            )}

            {form.task_answer_type === "file" && (
              <p className="text-sm text-muted-foreground">
                Workers can upload up to 10 response files per question
                (images, audio, video, or PDF).
              </p>
            )}
              {uploadProgress !== null && (
                <div className="space-y-1">
                  <progress
                    className="w-full"
                    max={100}
                    value={uploadProgress}
                    aria-label="File upload progress"
                  />
                  <p className="text-xs text-muted-foreground">
                    Uploading files: {Math.round(uploadProgress)}%
                  </p>
                </div>
              )}
            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" disabled={uploading} onClick={() => navigate("/tasks")}>
                Cancel
              </Button>
              <Button type="submit" disabled={uploading || sourceLoading}>
                {uploading
                  ? uploadProgress === null
                    ? "Creating tasks..."
                    : `Uploading ${Math.round(uploadProgress)}%`
                  : bulkMode
                    ? "Create task series"
                    : "Create task"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
