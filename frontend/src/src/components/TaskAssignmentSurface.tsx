import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import {
  emptyAnnotationDocument,
  type MediaAnnotationDocument,
} from "@/api/annotations";
import {
  type AssignmentView,
  type QuestionnaireQuestion,
  type ResponseFile,
} from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const MediaAnnotationEditor = lazy(
  () => import("@/components/MediaAnnotationEditor"),
);

type AnswerValue = string | string[];
type AnswerFiles = Record<string, File[]>;

interface TaskAssignmentSurfaceProps {
  view: AssignmentView;
  review: boolean;
  onSubmit: (
    answer: Record<string, unknown>,
    files: AnswerFiles,
    onProgress: (percentage: number) => void,
  ) => Promise<void>;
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
  onReview,
}: TaskAssignmentSurfaceProps) {
  const questions = view.data_json.questions || [];
  const options = view.data_json.options || [];
  const instruction = view.data_json.instruction || "";
  const initialAnswers = useMemo(() => {
    if (view.task_answer_type === "questionnaire") {
      return view.result_data_json?.answers || {};
    }
    return {
      answer:
        view.result_data_json?.answer ||
        (view.task_answer_type === "multiple_choice" ||
        view.task_answer_type === "file"
          ? []
          : ""),
    };
  }, [view.result_data_json, view.task_answer_type]);
  const initialAnnotation = useMemo(
    () => view.result_data_json?.annotation || emptyAnnotationDocument,
    [view.result_data_json?.annotation],
  );
  const [answers, setAnswers] = useState<Record<string, AnswerValue>>(initialAnswers);
  const [annotation, setAnnotation] =
    useState<MediaAnnotationDocument>(initialAnnotation);
  const [answerFiles, setAnswerFiles] = useState<AnswerFiles>({});
  const [mediaIndex, setMediaIndex] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);

  useEffect(() => {
    setAnswers(initialAnswers);
    setAnnotation(initialAnnotation);
    setAnswerFiles({});
    setMediaIndex(0);
    setUploadProgress(null);
  }, [initialAnnotation, initialAnswers, view.assignment_id]);

  const updateAnswer = (key: string, value: AnswerValue) =>
    setAnswers((current) => ({ ...current, [key]: value }));

  const toggleOption = (key: string, option: string) => {
    const selected = Array.isArray(answers[key]) ? (answers[key] as string[]) : [];
    updateAnswer(
      key,
      selected.includes(option)
        ? selected.filter((item) => item !== option)
        : [...selected, option],
    );
  };

  const setFiles = (key: string, files: FileList | null) =>
    setAnswerFiles((current) => ({
      ...current,
      [key]: Array.from(files || []),
    }));

  const requiredQuestions: QuestionnaireQuestion[] = questions;
  const isAnswerComplete = (key: string, type: string, answerOptions: string[]) => {
    if (type === "file") return (answerFiles[key]?.length || 0) > 0;
    if (type === "text") return typeof answers[key] === "string" && answers[key].trim().length > 0;
    if (type === "single_choice") return answerOptions.includes(String(answers[key] || ""));
    return Array.isArray(answers[key]) && (answers[key] as string[]).some((item) => answerOptions.includes(item));
  };

  const canSubmit = view.task_answer_type === "annotation"
    ? annotation.items.length > 0
    : view.task_answer_type === "questionnaire"
      ? requiredQuestions.length > 0 && requiredQuestions.every((question) =>
        isAnswerComplete(question.id, question.answer_type, question.options || []),
      )
      : isAnswerComplete(
          "answer",
          view.task_answer_type,
          options,
        );

  const submit = async () => {
    if (Object.values(answerFiles).some((files) => files.length > 10)) {
      setSubmitError("You can upload up to 10 files per question.");
      return;
    }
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
      await onSubmit(payload, answerFiles, setUploadProgress);
    } catch {
      setSubmitError("Could not submit your response. Check the files and try again.");
    } finally {
      setSubmitting(false);
    }
  };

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
          disabled={review}
          onChange={(event) => setFiles(key, event.target.files)}
        />
        <p className="text-xs text-muted-foreground">Up to 10 files per question and 5 GB total per response.</p>
        {(answerFiles[key] || []).map((file) => (
          <p key={`${file.name}-${file.lastModified}`} className="text-xs text-muted-foreground">
            {file.name} · {(file.size / (1024 * 1024)).toFixed(1)} MB
          </p>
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
                onChange={setAnnotation}
              />
            </Suspense>
          ) : view.task_answer_type === "questionnaire"
            ? requiredQuestions.map((question, index) => (
                <section key={question.id} className="space-y-3 rounded-md border p-4">
                  <h3 className="font-medium">{index + 1}. {question.prompt}</h3>
                  <p className="text-xs text-muted-foreground">{answerLabel(question.answer_type)}</p>
                  {renderAnswerField(question.id, question.answer_type, question.options || [])}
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
          <div className="flex justify-end gap-3">
            {review ? (
              <>
                <Button variant="destructive" onClick={() => onReview?.("reject")}>Reject</Button>
                <Button onClick={() => onReview?.("accept")}>Approve</Button>
              </>
            ) : (
              <Button onClick={submit} disabled={!canSubmit || submitting}>
                {submitting ? "Submitting..." : "Submit response"}
              </Button>
            )}
          </div>
        </CardContent>
      </Card>
    </main>
  );
}
