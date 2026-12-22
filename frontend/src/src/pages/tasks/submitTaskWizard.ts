import type { Dispatch, FormEvent, SetStateAction } from "react";
import type { NavigateFunction } from "react-router-dom";
import { isAnnotationAnswer } from "@/api/annotations";
import {
  clearTaskFileUploadState, createBulkTasks, createTask,
  type TaskAnswerType, type TaskContentType, type TaskResource,
} from "@/api/tasks";
import {
  answerTypeSupportsContent, clearTaskUploadDraft, fileIdentity, parseOptions, requestErrorMessage,
  saveTaskUploadDraft, uploadDraftFiles,
  type QuestionDraft, type SelectedFile, type TaskUploadDraft,
} from "./taskWizardHelpers";

type Submission = {
  bulkMode: boolean;
  form: {
    campaign_id: string;
    reward: string;
    time_limit_minutes: string;
    required_assignments: string;
    max_assignments_per_worker: string;
    task_content_type: string;
    task_answer_type: string;
    instruction: string;
    options: string;
  };
  sourceTaskId: string | null;
  sourceLoading: boolean;
  files: SelectedFile[];
  sourceResources: TaskResource[];
  isMedia: boolean;
  isQuestionnaire: boolean;
  isChoiceAnswer: boolean;
  questions: QuestionDraft[];
  draftStorageKey: string | null;
  sourceExtraData: Record<string, unknown>;
  unlimitedWorkerAssignments: boolean;
  discardCreatedTask: (taskId: string, campaignId?: string) => Promise<void>;
  setError: Dispatch<SetStateAction<string>>;
  setUploadProgress: Dispatch<SetStateAction<number | null>>;
  setUploading: Dispatch<SetStateAction<boolean>>;
  setUploadDraft: Dispatch<SetStateAction<TaskUploadDraft | null>>;
  setResumeFiles: Dispatch<SetStateAction<File[]>>;
  setResumeError: Dispatch<SetStateAction<string>>;
  navigate: NavigateFunction;
};

export async function submitTaskWizard(
  event: FormEvent<HTMLFormElement>,
  {
    bulkMode, form, sourceTaskId, sourceLoading, files, sourceResources,
    isMedia, isQuestionnaire, isChoiceAnswer, questions, draftStorageKey,
    sourceExtraData, unlimitedWorkerAssignments, discardCreatedTask,
    setError, setUploadProgress, setUploading, setUploadDraft, setResumeFiles,
    setResumeError, navigate,
  }: Submission,
) {
  event.preventDefault();
  setError("");
  setUploadProgress(null);
  const selectedFiles: Array<SelectedFile & { questionKey?: string }> = isQuestionnaire
    ? questions.flatMap((question) => question.referenceFile
      ? [{ ...question.referenceFile, questionKey: question.id }]
      : [])
    : files;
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
      isAnnotationAnswer(form.task_answer_type) &&
      !answerTypeSupportsContent(form.task_answer_type, form.task_content_type)
    ) {
      setError("The annotation response type is incompatible with the content type.");
      return;
    }
    if (
      isAnnotationAnswer(form.task_answer_type) &&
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
      questions.some((question) => !question.prompt.trim())
    ) {
      setError("Enter text for every questionnaire question.");
      return;
    }
    if (selectedFiles.length > 0 && !draftStorageKey) {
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
      ...(isAnnotationAnswer(taskType)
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
          ...(sourceTaskId && isQuestionnaire
            ? { source_resource_ids: questions.flatMap((question) =>
              question.sourceResource ? [question.sourceResource.id] : []) }
            : {}),
          data_json: taskData,
        }),
      ];

    if (selectedFiles.length > 0) {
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
        entries: selectedFiles.map((selectedFile, index) => ({
          taskId: bulkMode ? tasks[index].id : tasks[0].id,
          campaignId: form.campaign_id,
          uploadToken: selectedFile.id,
          ...(selectedFile.questionKey ? { questionKey: selectedFile.questionKey } : {}),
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
            file: selectedFiles[index].file,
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
          clearTaskFileUploadState(entry.taskId, entry, entry.uploadToken, entry.questionKey),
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
}
