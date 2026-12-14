import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  emptyAnnotationDocument,
  type MediaAnnotationDocument,
} from "@/api/annotations";
import {
  type AssignmentView,
  type ResponseFile,
  type StoredQuestionnaireQuestion,
} from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const MediaAnnotationEditor = lazy(
  () => import("@/components/MediaAnnotationEditor"),
);

type AnswerValue = string | string[];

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
  onReview?: (action: "accept" | "reject") => Promise<void>;
}

function answerLabel(type: string): string {
  return type.replace(/_/g, " ");
}

function ResponseFilePreview({ file }: { file: ResponseFile }) {
  if (file.content_type.startsWith("image/")) {
    return <img src={file.url} alt={file.original_name} className="max-h-96 max-w-full object-contain" />;
  }
  if (file.content_type.startsWith("audio/")) {
    return <audio controls preload="metadata" src={file.url} className="w-full" />;
  }
  if (file.content_type.startsWith("video/")) {
    return <video controls preload="metadata" src={file.url} className="max-h-96 w-full rounded-md bg-black" />;
  }
  return (
    <a className="text-primary underline" href={file.url} target="_blank" rel="noreferrer">
      Download {file.original_name}
    </a>
  );
}

function QuestionnaireResource({
  file,
}: {
  file: AssignmentView["resource_files"][number];
}) {
  if (file.content_type?.startsWith("image/")) {
    return (
      <img
        src={file.url}
        alt={file.original_name}
        className="max-h-[28rem] max-w-full rounded-md object-contain"
      />
    );
  }
  if (file.content_type?.startsWith("video/")) {
    return (
      <video
        controls
        preload="metadata"
        src={file.url}
        className="max-h-[28rem] w-full rounded-md bg-black"
      />
    );
  }
  if (file.content_type?.startsWith("audio/")) {
    return <audio controls preload="metadata" src={file.url} className="w-full" />;
  }
  return (
    <a className="text-primary underline" href={file.url} target="_blank" rel="noreferrer">
      Open {file.original_name}
    </a>
  );
}

export default function TaskAssignmentSurface({
  view,
  review,
  onSubmit,
  onSaveDraft,
  onUploadFiles,
  onDeleteResponseFile,
  onReview,
}: TaskAssignmentSurfaceProps) {
  const questions = view.data_json.questions || [];
  const options = view.data_json.options || [];
  const instruction = view.data_json.instruction || "";
  const initialAnswers = useMemo(() => {
    const savedResult = review
      ? view.result_data_json
      : view.draft_data_json || view.result_data_json;
    if (view.task_answer_type === "questionnaire") {
      return { ...(savedResult?.answers || {}) };
    }
    if (view.task_answer_type === "file") {
      const uploadedIds = view.result_files
        .filter((file) => file.question_key === "answer")
        .map((file) => file.id);
      const savedIds = savedResult?.answer;
      return {
        answer:
          Array.isArray(savedIds) && savedIds.length > 0
            ? savedIds
            : uploadedIds,
      };
    }
    return {
      answer:
        savedResult?.answer ||
        (view.task_answer_type === "multiple_choice" ? [] : ""),
    };
  }, [
    questions,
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
  const [draftSaving, setDraftSaving] = useState(false);
  const [draftError, setDraftError] = useState("");
  const [fileError, setFileError] = useState("");
  const [draftSavedAt, setDraftSavedAt] = useState<string | null>(
    view.draft_updated_at || null,
  );
  const [draftRevision, setDraftRevision] = useState(0);
  const draftRevisionRef = useRef(0);
  const savedRevisionRef = useRef(0);
  const saveInFlightRef = useRef<Promise<void> | null>(null);
  const latestDraftRef = useRef<Record<string, unknown>>({});
  const saveDraftRef = useRef<() => Promise<void>>(async () => {});

  const draftData = useMemo(
    () =>
      view.task_answer_type === "annotation"
        ? { annotation }
        : view.task_answer_type === "questionnaire"
          ? { answers: { ...answers } }
          : { answer: answers.answer ?? "" },
    [annotation, answers, view.task_answer_type],
  );

  useEffect(() => {
    setAnswers(initialAnswers);
    setAnnotation(initialAnnotation);
    setUploadedFiles(view.result_files);
    setMediaIndex(0);
    setUploadProgress(null);
    setDraftSavedAt(view.draft_updated_at || null);
    draftRevisionRef.current = 0;
    savedRevisionRef.current = 0;
    setDraftRevision(0);
    setDraftError("");
    setFileError("");
  }, [
    initialAnnotation,
    initialAnswers,
    view.assignment_id,
    view.draft_updated_at,
    view.result_files,
  ]);

  useEffect(() => {
    latestDraftRef.current = draftData;
  }, [draftData]);

  const markDraftChanged = () => {
    const revision = draftRevisionRef.current + 1;
    draftRevisionRef.current = revision;
    setDraftRevision(revision);
  };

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

  const requiredQuestions: StoredQuestionnaireQuestion[] = questions;
  const isAnswerComplete = (key: string, type: string, answerOptions: string[]) => {
    if (type === "file") {
      const uploadedIds = new Set(
        uploadedFiles
          .filter((file) => file.question_key === key)
          .map((file) => file.id),
      );
      return (
        Array.isArray(answers[key]) &&
        (answers[key] as string[]).some((fileId) => uploadedIds.has(fileId))
      );
    }
    if (type === "text") return typeof answers[key] === "string" && answers[key].trim().length > 0;
    if (type === "single_choice") return answerOptions.includes(String(answers[key] || ""));
    return Array.isArray(answers[key]) && (answers[key] as string[]).some((item) => answerOptions.includes(item));
  };

  const canSubmit = view.task_answer_type === "annotation"
    ? annotation.items.length > 0
    : view.task_answer_type === "questionnaire"
      ? requiredQuestions.length > 0 && requiredQuestions.every((question) =>
        question.answer_type !== "file" &&
        isAnswerComplete(question.id, question.answer_type, question.options || []),
      )
      : isAnswerComplete(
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
        view.task_answer_type === "annotation"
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

  const saveDraft = useCallback(async () => {
    if (review || !onSaveDraft || uploadingFiles) return;
    if (saveInFlightRef.current) {
      await saveInFlightRef.current;
      if (savedRevisionRef.current < draftRevisionRef.current) {
        await saveDraftRef.current();
      }
      return;
    }
    if (savedRevisionRef.current >= draftRevisionRef.current) return;

    const revision = draftRevisionRef.current;
    const snapshot = latestDraftRef.current;
    let savedSuccessfully = false;
    setDraftSaving(true);
    setDraftError("");
    const request = onSaveDraft(snapshot)
      .then((savedAt) => {
        savedSuccessfully = true;
        savedRevisionRef.current = revision;
        setDraftSavedAt(savedAt);
      })
      .catch(() => {
        setDraftError("Could not save your progress. It will be retried.");
      });
    saveInFlightRef.current = request;
    try {
      await request;
    } finally {
      saveInFlightRef.current = null;
      setDraftSaving(false);
    }
    if (savedSuccessfully && savedRevisionRef.current < draftRevisionRef.current) {
      await saveDraftRef.current();
    }
  }, [onSaveDraft, review, uploadingFiles]);

  useEffect(() => {
    saveDraftRef.current = saveDraft;
  }, [saveDraft]);

  useEffect(() => {
    if (review || !onSaveDraft || draftRevision <= savedRevisionRef.current) {
      return;
    }
    const timeoutId = window.setTimeout(
      () => void saveDraftRef.current(),
      1_500,
    );
    return () => window.clearTimeout(timeoutId);
  }, [draftRevision, onSaveDraft, review]);

  useEffect(() => {
    if (review || !onSaveDraft) return;
    const intervalId = window.setInterval(() => {
      if (draftRevisionRef.current > savedRevisionRef.current) {
        void saveDraftRef.current();
      }
    }, 30_000);
    const saveOnHide = () => {
      if (
        document.visibilityState === "hidden" &&
        draftRevisionRef.current > savedRevisionRef.current
      ) {
        void saveDraftRef.current();
      }
    };
    document.addEventListener("visibilitychange", saveOnHide);
    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", saveOnHide);
    };
  }, [onSaveDraft, review, view.assignment_id]);

  const renderAnswerField = (
    key: string,
    type: string,
    answerOptions: string[],
  ) => {
    if (type === "text") {
      return (
        <textarea
          className="min-h-28 w-full rounded-md border bg-background p-3 text-sm"
          value={typeof answers[key] === "string" ? answers[key] as string : ""}
          onChange={(event) => updateAnswer(key, event.target.value)}
          disabled={review}
          placeholder="Enter your answer"
        />
      );
    }
    if (type === "single_choice") {
      return (
        <div className="space-y-2">
          {answerOptions.map((option) => (
            <label key={option} className="flex items-center gap-3 rounded-md border p-3">
              <input
                type="radio"
                name={`answer-${key}`}
                value={option}
                checked={answers[key] === option}
                onChange={() => updateAnswer(key, option)}
                disabled={review}
              />
              {option}
            </label>
          ))}
        </div>
      );
    }
    if (type === "multiple_choice") {
      return (
        <div className="space-y-2">
          {answerOptions.map((option) => (
            <label key={option} className="flex items-center gap-3 rounded-md border p-3">
              <input
                type="checkbox"
                value={option}
                checked={Array.isArray(answers[key]) && (answers[key] as string[]).includes(option)}
                onChange={() => toggleOption(key, option)}
                disabled={review}
              />
              {option}
            </label>
          ))}
        </div>
      );
    }
    return (
      <div className="space-y-2">
        <input
          type="file"
          accept="image/*,audio/*,video/*,application/pdf"
          multiple
          disabled={review || uploadingFiles}
          onChange={(event) => {
            void uploadFiles(key, event.target.files);
            event.currentTarget.value = "";
          }}
        />
        <p className="text-xs text-muted-foreground">Up to 10 files per question and 5 GB total per response.</p>
        {uploadedFiles
          .filter((file) => file.question_key === key)
          .map((file) => (
            <div
              key={file.id}
              className="flex items-center justify-between gap-3 rounded-md border px-3 py-2"
            >
              <span className="truncate text-sm">{file.original_name}</span>
              {!review && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={uploadingFiles}
                  onClick={() => void removeUploadedFile(file)}
                >
                  Remove
                </Button>
              )}
            </div>
        ))}
      </div>
    );
  };

  return (
    <main className="mx-auto flex min-h-[calc(100vh-65px)] w-full max-w-4xl flex-col gap-6 p-6">
      {view.task_answer_type !== "questionnaire" && (
        <Card>
          <CardHeader><CardTitle>Task content</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <p className="whitespace-pre-wrap text-base">{instruction || "No additional instructions."}</p>
            {view.task_answer_type !== "annotation" &&
              view.task_content_type === "image" &&
              view.resource_files.length > 0 && (
              <div className="space-y-3">
                <div className="flex min-h-64 items-center justify-center rounded-lg bg-muted p-3">
                  <img
                    src={view.resource_files[mediaIndex].url}
                    alt={view.resource_files[mediaIndex].original_name}
                    className="max-h-[28rem] max-w-full object-contain"
                  />
                </div>
                {view.resource_files.length > 1 && (
                  <div className="flex items-center justify-between">
                    <Button variant="outline" disabled={mediaIndex === 0} onClick={() => setMediaIndex((index) => index - 1)}>Previous</Button>
                    <span className="text-sm text-muted-foreground">{mediaIndex + 1} / {view.resource_files.length}</span>
                    <Button variant="outline" disabled={mediaIndex === view.resource_files.length - 1} onClick={() => setMediaIndex((index) => index + 1)}>Next</Button>
                  </div>
                )}
              </div>
            )}
            {view.task_answer_type !== "annotation" &&
              view.task_content_type === "video" &&
              view.resource_files.map((file) => (
              <video key={file.id} className="max-h-[28rem] w-full rounded-lg bg-black" controls preload="metadata" src={file.url} />
            ))}
            {view.task_answer_type !== "annotation" &&
              view.task_content_type === "audio" &&
              view.resource_files.map((file) => (
              <div key={file.id} className="space-y-1">
                <p className="text-sm text-muted-foreground">{file.original_name}</p>
                <audio className="w-full" controls preload="metadata" src={file.url} />
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>
            {view.task_answer_type === "annotation"
              ? "Media annotation"
              : view.task_answer_type === "questionnaire"
                ? "Questionnaire"
                : "Response"}
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-5">
          {view.task_answer_type === "questionnaire" &&
            view.resource_files.length > 0 && (
              <section className="space-y-2">
                <h3 className="text-sm font-medium">Reference media</h3>
                {view.resource_files.map((file) => (
                  <QuestionnaireResource key={file.id} file={file} />
                ))}
              </section>
            )}
          {view.task_answer_type === "annotation" ? (
            <Suspense fallback={<p className="text-sm text-muted-foreground">Loading annotation tools...</p>}>
              <MediaAnnotationEditor
                contentType={view.task_content_type}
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
                  <p className="text-xs text-muted-foreground">{answerLabel(question.answer_type)}</p>
                  {question.answer_type === "file" ? (
                    <p className="text-sm text-destructive">
                      This legacy questionnaire uses file answers and can no longer be submitted.
                    </p>
                  ) : (
                    renderAnswerField(question.id, question.answer_type, question.options || [])
                  )}
                </section>
              ))
            : renderAnswerField("answer", view.task_answer_type, options)}

          {review && view.result_files.length > 0 && (
            <section className="space-y-3 border-t pt-4">
              <h3 className="font-medium">Response files</h3>
              {view.result_files.map((file) => (
                <div key={file.id} className="space-y-2 rounded-md border p-3">
                  <p className="text-xs text-muted-foreground">
                    {file.question_key === "answer"
                      ? "Response"
                      : questions.find((question) => question.id === file.question_key)?.prompt ||
                        file.question_key}
                  </p>
                  <p className="text-sm">{file.original_name}</p>
                  <ResponseFilePreview file={file} />
                </div>
              ))}
            </section>
          )}

          {!review && submitError && (
            <p className="text-sm text-destructive">{submitError}</p>
          )}
          {!review && fileError && (
            <p className="text-sm text-destructive">{fileError}</p>
          )}
          {!review && uploadProgress !== null && (
            <div className="space-y-1">
              <progress
                className="w-full"
                max={100}
                value={uploadProgress}
                aria-label="Response upload progress"
              />
              <p className="text-xs text-muted-foreground">
                Uploading response files: {Math.round(uploadProgress)}%
              </p>
            </div>
          )}
          {!review && (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
              <div aria-live="polite" className="text-sm text-muted-foreground">
                {draftSaving
                  ? "Saving progress..."
                  : draftError
                    ? draftError
                    : draftSavedAt
                      ? `Saved at ${new Date(draftSavedAt).toLocaleTimeString()}`
                      : "Progress not saved yet"}
              </div>
              <Button
                type="button"
                variant="outline"
                disabled={
                  !onSaveDraft ||
                  draftSaving ||
                  uploadingFiles ||
                  draftRevision <= savedRevisionRef.current
                }
                onClick={() => void saveDraftRef.current()}
              >
                Save now
              </Button>
            </div>
          )}
          <div className="flex justify-end gap-3">
            {review ? (
              <>
                <Button variant="destructive" onClick={() => onReview?.("reject")}>Reject</Button>
                <Button onClick={() => onReview?.("accept")}>Approve</Button>
              </>
            ) : (
              <Button
                onClick={submit}
                disabled={!canSubmit || submitting || uploadingFiles}
              >
                {submitting ? "Submitting..." : "Submit response"}
              </Button>
            )}
          </div>
        </CardContent>
      </Card>
    </main>
  );
}
