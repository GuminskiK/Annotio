import { useEffect, useState } from "react";
import axios from "axios";
import { useNavigate } from "react-router-dom";
import { clearTaskFileUploadState } from "@/api/tasks";
import {
  readTaskUploadDraft, saveTaskUploadDraft, clearTaskUploadDraft,
  matchDraftFiles, uploadDraftFiles, requestErrorMessage, type TaskUploadDraft,
} from "./taskWizardHelpers";

export function useTaskUploadRecovery(
  draftStorageKey: string | null,
  discardCreatedTask: (taskId: string, campaignId?: string) => Promise<void>,
) {
  const navigate = useNavigate();
  const [uploadDraft, setUploadDraft] = useState<TaskUploadDraft | null>(() =>
    draftStorageKey ? readTaskUploadDraft(draftStorageKey) : null,
  );
  const [resumeFiles, setResumeFiles] = useState<File[]>([]);
  const [resumeError, setResumeError] = useState("");
  const [resumeProgress, setResumeProgress] = useState<number | null>(null);
  const [resuming, setResuming] = useState(false);

  useEffect(() => {
    setUploadDraft(
      draftStorageKey ? readTaskUploadDraft(draftStorageKey) : null,
    );
  }, [draftStorageKey]);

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
          clearTaskFileUploadState(entry.taskId, entry, entry.uploadToken, entry.questionKey),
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
          clearTaskFileUploadState(entry.taskId, entry, entry.uploadToken, entry.questionKey),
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

  return {
    uploadDraft, setUploadDraft, resumeFiles, setResumeFiles, resumeError,
    setResumeError, resumeProgress, setResumeProgress, resuming,
    matchingResumeFiles, resumeUpload, discardUploadDraft,
  };
}
