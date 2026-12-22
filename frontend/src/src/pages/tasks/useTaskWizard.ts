import { useEffect, useState } from "react";
import type React from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { getCampaign, getMyCampaigns, type Campaign } from "@/api/campaigns";
import { isAnnotationAnswer } from "@/api/annotations";
import { useAuth } from "@/context/AuthContext";
import {
  deactivateTask,
  deleteTask, getTask, getTaskResources,
  type TaskAnswerType, type TaskContentType, type TaskResource,
} from "@/api/tasks";
import {
  taskUploadDraftStorageKey,
  answerTypeSupportsContent, createQuestion,
  type SelectedFile, type QuestionDraft,
} from "./taskWizardHelpers";
import { useTaskUploadRecovery } from "./useTaskUploadRecovery";
import { submitTaskWizard } from "./submitTaskWizard";

export function useTaskWizard() {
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
  const [form, setForm] = useState({
    campaign_id: searchParams.get("campaign_id") || "",
    reward: "1",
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
          task_answer_type: sourceTask.task_answer_type === "annotation" && sourceTask.task_content_type !== "video"
            ? sourceTask.task_content_type === "audio" ? "range_annotation" : "box_annotation"
            : sourceTask.task_answer_type,
          instruction: String(sourceTask.data_json.instruction || ""),
          options:
            isAnnotationAnswer(sourceTask.task_answer_type)
              ? (sourceTask.data_json.annotation_labels || []).join("\n")
              : sourceChoiceOptions,
        }));
        setQuestions(
          sourceQuestionnaire && sourceQuestions.length > 0
            ? sourceQuestions.map((question) => ({
              id: question.id,
              prompt: question.prompt,
              answer_type: question.answer_type,
              options: question.options?.join("\n") || "",
              referenceFile: null,
              sourceResource: resources.find((resource) => resource.question_key === question.id) || null,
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
  const {
    uploadDraft, setUploadDraft, resumeFiles, setResumeFiles, resumeError,
    setResumeError, resumeProgress, setResumeProgress, resuming,
    matchingResumeFiles, resumeUpload, discardUploadDraft,
  } = useTaskUploadRecovery(draftStorageKey, discardCreatedTask);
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
            : answerTypeSupportsContent(current.task_answer_type, contentType)
              ? current.task_answer_type
              : "text",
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

  const updateQuestion = (id: string, key: "prompt" | "answer_type" | "options", value: string) =>
    setQuestions((current) =>
      current.map((question) =>
        question.id === id ? { ...question, [key]: value } : question,
      ),
    );

  const submit = (event: React.FormEvent<HTMLFormElement>) =>
    submitTaskWizard(event, {
      bulkMode, form, sourceTaskId, sourceLoading, files, sourceResources,
      isMedia, isQuestionnaire, isChoiceAnswer, questions, draftStorageKey,
      sourceExtraData, unlimitedWorkerAssignments, discardCreatedTask,
      setError, setUploadProgress, setUploading, setUploadDraft, setResumeFiles,
      setResumeError, navigate,
    });

  return {
    navigate, sourceTaskId, campaigns, files, setFiles, sourceResources, sourceLoading,
    questions, setQuestions, bulkMode, setBulkMode, questionnaireLock,
    unlimitedWorkerAssignments, setUnlimitedWorkerAssignments, error, uploadProgress,
    uploading, uploadDraft, resumeFiles, setResumeFiles, resumeError, setResumeError,
    resumeProgress, setResumeProgress, resuming, form, update, isQuestionnaire,
    isMedia, isChoiceAnswer, changeContentType, changeAnswerType, updateQuestion,
    submit, matchingResumeFiles, resumeUpload, discardUploadDraft,
  };
}
