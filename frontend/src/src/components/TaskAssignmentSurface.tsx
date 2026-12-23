import {
  lazy,
  Suspense,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  emptyAnnotationDocument,
  isAnnotationAnswer,
  type MediaAnnotationDocument,
} from "@/api/annotations";
import {
  type AssignmentView,
  type ResponseFile,
  type QuestionnaireQuestion,
} from "@/api/tasks";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { QuestionnaireResource, ResponseFilesPreview } from "./task-assignment/AssignmentMedia";
import { AssignmentAnswerField } from "./task-assignment/AssignmentAnswerField";
import { AssignmentContent } from "./task-assignment/AssignmentContent";
import { useAssignmentDraft } from "./task-assignment/useAssignmentDraft";
import { AssignmentActions } from "./task-assignment/AssignmentActions";
import { getInitialAnswers, isAnswerComplete } from "./task-assignment/assignmentAnswers";

const MediaAnnotationEditor = lazy(
  () => import("@/components/MediaAnnotationEditor"),
);

type AnswerValue = string | string[];

export interface DisputeReviewContext {
  rejectionReason: string | null;
  workerReason: string;
}

interface TaskAssignmentSurfaceProps {
  view: AssignmentView;
  review: boolean;
  onSubmit: (answer: Record<string, unknown>) => Promise<void>;
  onSaveDraft?: (draft: Record<string, unknown>) => Promise<string>;
  onUploadFiles?: (
    questionKey: string,
    files: File[],
    onProgress: (percentage: number) => void,
  ) => Promise<ResponseFile[]>;
  onDeleteResponseFile?: (fileId: string) => Promise<void>;
  onReview?: (action: "accept" | "reject", reason?: string) => Promise<void>;
  disputeContext?: DisputeReviewContext;
  onResolveDispute?: (decision: "worker_won" | "auditor_won") => Promise<void>;
}

export default function TaskAssignmentSurface({
  view,
  review,
  onSubmit,
  onSaveDraft,
  onUploadFiles,
  onDeleteResponseFile,
  onReview,
  disputeContext,
  onResolveDispute,
}: TaskAssignmentSurfaceProps) {
  const questions = view.data_json.questions || [];
  const options = view.data_json.options || [];
  const instruction = view.data_json.instruction || "";
  const isAnnotation = isAnnotationAnswer(view.task_answer_type);
  const initialAnswers = useMemo(() => getInitialAnswers(
    view.result_data_json,
    view.draft_data_json,
    view.result_files,
    view.task_answer_type,
    review,
  ), [
    review,
    view.draft_data_json,
    view.result_data_json,
    view.result_files,
    view.task_answer_type,
  ]);
  const initialAnnotation = useMemo(
    () =>
      (review
        ? view.result_data_json?.annotation
        : view.draft_data_json?.annotation ||
        view.result_data_json?.annotation) || emptyAnnotationDocument,
    [
      review,
      view.draft_data_json?.annotation,
      view.result_data_json?.annotation,
    ],
  );
  const [answers, setAnswers] = useState<Record<string, AnswerValue>>(initialAnswers);
  const [annotation, setAnnotation] =
    useState<MediaAnnotationDocument>(initialAnnotation);
  const [uploadedFiles, setUploadedFiles] = useState<ResponseFile[]>(
    view.result_files,
  );
  const [mediaIndex, setMediaIndex] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploadingFiles, setUploadingFiles] = useState(false);
  const [fileError, setFileError] = useState("");

  const draftData = useMemo(
    () =>
      isAnnotation
        ? { annotation }
        : view.task_answer_type === "questionnaire"
          ? { answers: { ...answers } }
          : { answer: answers.answer ?? "" },
    [annotation, answers, isAnnotation, view.task_answer_type],
  );

  const {
    draftSaving, draftError, draftSavedAt, draftRevision, savedRevisionRef,
    saveDraftRef, markDraftChanged, resetDraftState,
  } = useAssignmentDraft({
    assignmentId: view.assignment_id, savedAt: view.draft_updated_at || null,
    draftData, review, uploadingFiles, onSaveDraft,
  });

  useEffect(() => {
    setAnswers(initialAnswers);
    setAnnotation(initialAnnotation);
    setUploadedFiles(view.result_files);
    setMediaIndex(0);
    setUploadProgress(null);
    resetDraftState(view.draft_updated_at || null);
    setFileError("");
  }, [
    initialAnnotation,
    initialAnswers,
    resetDraftState,
    view.assignment_id,
    view.draft_updated_at,
    view.result_files,
  ]);

  const updateAnswer = (key: string, value: AnswerValue) => {
    setAnswers((current) => ({ ...current, [key]: value }));
    markDraftChanged();
  };

  const updateAnnotation = (value: MediaAnnotationDocument) => {
    setAnnotation(value);
    markDraftChanged();
  };

  const toggleOption = (key: string, option: string) => {
    const selected = Array.isArray(answers[key]) ? (answers[key] as string[]) : [];
    updateAnswer(
      key,
      selected.includes(option)
        ? selected.filter((item) => item !== option)
        : [...selected, option],
    );
  };

  const uploadFiles = async (key: string, fileList: FileList | null) => {
    const files = Array.from(fileList || []);
    if (files.length === 0 || !onUploadFiles) return;
    const existingCount = uploadedFiles.filter(
      (file) => file.question_key === key,
    ).length;
    if (existingCount + files.length > 10) {
      setFileError("You can upload up to 10 files per question.");
      return;
    }

    setUploadingFiles(true);
    setFileError("");
    setUploadProgress(0);
    try {
      const newFiles = await onUploadFiles(key, files, setUploadProgress);
      setUploadedFiles((current) => [...current, ...newFiles]);
      const ids = newFiles.map((file) => file.id);
      setAnswers((current) => ({
        ...current,
        [key]: [
          ...(Array.isArray(current[key]) ? current[key] as string[] : []),
          ...ids,
        ],
      }));
      markDraftChanged();
    } catch {
      setFileError("Could not upload the selected files. Please try again.");
    } finally {
      setUploadingFiles(false);
      setUploadProgress(null);
    }
  };

  const removeUploadedFile = async (file: ResponseFile) => {
    if (!onDeleteResponseFile) return;
    setFileError("");
    setUploadingFiles(true);
    try {
      await onDeleteResponseFile(file.id);
      setUploadedFiles((current) =>
        current.filter((uploaded) => uploaded.id !== file.id),
      );
      setAnswers((current) => ({
        ...current,
        [file.question_key]: Array.isArray(current[file.question_key])
          ? (current[file.question_key] as string[]).filter(
            (fileId) => fileId !== file.id,
          )
          : [],
      }));
      markDraftChanged();
    } catch {
      setFileError("Could not remove the uploaded file. Please try again.");
    } finally {
      setUploadingFiles(false);
    }
  };

  const requiredQuestions: QuestionnaireQuestion[] = questions;

  const canSubmit = isAnnotation
    ? annotation.items.length > 0
    : view.task_answer_type === "questionnaire"
      ? requiredQuestions.length > 0 && requiredQuestions.every((question) =>
        isAnswerComplete(answers, uploadedFiles, question.id, question.answer_type, question.options || []),
      )
      : isAnswerComplete(
        answers,
        uploadedFiles,
        "answer",
        view.task_answer_type,
        options,
      );

  const submit = async () => {
    if (uploadingFiles) return;
    setSubmitting(true);
    setSubmitError("");
    setUploadProgress(null);
    try {
      const payload =
        isAnnotation
          ? { annotation }
          : view.task_answer_type === "questionnaire"
            ? { answers: { ...answers } }
            : { answer: answers.answer ?? "" };
      await onSubmit(payload);
    } catch {
      setSubmitError("Could not submit your response. Check the files and try again.");
    } finally {
      setSubmitting(false);
    }
  };

  const answerFieldProps = {
    answers, review, uploadingFiles, uploadedFiles, updateAnswer, toggleOption,
    uploadFiles, removeUploadedFile,
  };

  return (
    <main className="mx-auto flex min-h-[calc(100vh-65px)] w-full max-w-4xl flex-col gap-6 p-6">
      {disputeContext && (
        <section className="grid gap-4 rounded-md border bg-muted/30 p-4 md:grid-cols-2">
          <div className="space-y-2">
            <h3 className="font-medium">Auditor&apos;s rejection reason</h3>
            <p className="whitespace-pre-wrap text-sm text-muted-foreground">
              {disputeContext.rejectionReason || "No rejection reason was recorded."}
            </p>
          </div>
          <div className="space-y-2">
            <h3 className="font-medium">Worker&apos;s appeal</h3>
            <p className="whitespace-pre-wrap text-sm text-muted-foreground">
              {disputeContext.workerReason}
            </p>
          </div>
        </section>
      )}
      {view.task_answer_type !== "questionnaire" && (
        <AssignmentContent {...{ view, instruction, mediaIndex, setMediaIndex }} />
      )}

      <Card>
        <CardHeader>
          <CardTitle>
            {isAnnotation
              ? "Media annotation"
              : view.task_answer_type === "questionnaire"
                ? "Questionnaire"
                : "Response"}
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-5">
          {isAnnotation ? (
            <Suspense fallback={<p className="text-sm text-muted-foreground">Loading annotation tools...</p>}>
              <MediaAnnotationEditor
                contentType={view.task_content_type}
                answerType={view.task_answer_type}
                resources={view.resource_files}
                labels={view.data_json.annotation_labels || []}
                value={annotation}
                readOnly={review}
                onChange={updateAnnotation}
              />
            </Suspense>
          ) : view.task_answer_type === "questionnaire"
            ? requiredQuestions.map((question, index) => (
              <section key={question.id} className="space-y-3 rounded-md border p-4">
                <h3 className="font-medium">{index + 1}. {question.prompt}</h3>
                {view.resource_files.filter((file) => file.question_key === question.id).map((file) => (
                  <QuestionnaireResource key={file.id} file={file} />
                ))}
                <AssignmentAnswerField questionKey={question.id} type={question.answer_type} answerOptions={question.options || []} {...answerFieldProps} />
              </section>
            ))
            : <AssignmentAnswerField questionKey="answer" type={view.task_answer_type} answerOptions={options} {...answerFieldProps} />}

          {review && view.result_files.length > 0 && (
            <ResponseFilesPreview files={view.result_files} questions={questions} />
          )}

          <AssignmentActions
            {...{
              review, submitError, fileError, uploadProgress, draftSaving, draftError,
              draftSavedAt, uploadingFiles, onReview, submit, canSubmit, submitting
            }}
            disputeReview={Boolean(disputeContext)}
            onResolveDispute={onResolveDispute}
            canSaveDraft={Boolean(onSaveDraft)}
            hasUnsavedChanges={draftRevision > savedRevisionRef.current}
            saveDraft={() => void saveDraftRef.current()}
          />
        </CardContent>
      </Card>
    </main>
  );
}
