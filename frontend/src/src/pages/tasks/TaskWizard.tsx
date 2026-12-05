import { useEffect, useState } from "react";
import type React from "react";
import axios from "axios";
import { useNavigate, useSearchParams } from "react-router-dom";
import { getMyCampaigns, type Campaign } from "@/api/campaigns";
import {
  createBulkTasks,
  createTask,
  deleteTask,
  uploadTaskFile,
  type TaskAnswerType,
  type TaskContentType,
} from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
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
const questionTypes = ["text", "single_choice", "multiple_choice", "file"] as const;
type QuestionType = (typeof questionTypes)[number];
type QuestionDraft = {
  id: string;
  prompt: string;
  answer_type: QuestionType;
  options: string;
};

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
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [files, setFiles] = useState<File[]>([]);
  const [questions, setQuestions] = useState<QuestionDraft[]>([createQuestion()]);
  const [bulkMode, setBulkMode] = useState(false);
  const [unlimitedWorkerAssignments, setUnlimitedWorkerAssignments] = useState(false);
  const [error, setError] = useState("");
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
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
      .then(setCampaigns)
      .catch(() => setError("Could not load campaigns."));
  }, []);

  const update = (key: string, value: string) =>
    setForm((current) => ({ ...current, [key]: value }));
  const isMedia = form.task_content_type !== "text";
  const isChoiceAnswer =
    form.task_answer_type === "single_choice" ||
    form.task_answer_type === "multiple_choice";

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
      if (isMedia && files.length === 0) {
        setError("Select at least one input file.");
        return;
      }

      const taskType = form.task_answer_type as TaskAnswerType;
      const taskData = {
        instruction: form.instruction,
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
      if (bulkMode) {
        const tasks = await createBulkTasks({
          ...common,
          data_json: taskData,
          file_count: files.length,
        });
        const totalBytes = files.reduce((total, file) => total + file.size, 0);
        let completedBytes = 0;
        try {
          for (let index = 0; index < tasks.length; index += 1) {
            const file = files[index];
            await uploadTaskFile(tasks[index].id, file, (percentage) => {
              setUploadProgress(
                ((completedBytes + (file.size * percentage) / 100) / totalBytes) *
                  100,
              );
            });
            completedBytes += file.size;
          }
        } catch (uploadError) {
          const cleanupResults = await Promise.allSettled(
            tasks.map((task) => deleteTask(task.id)),
          );
          if (cleanupResults.some((result) => result.status === "rejected")) {
            throw new Error(
              "Some tasks could not be removed after the upload failed. Please review the task list.",
            );
          }
          throw uploadError;
        }
      } else {
        if (taskType === "questionnaire" && questions.some((question) => !question.prompt.trim())) {
          setError("Enter text for every questionnaire question.");
          return;
        }
        const task = await createTask({
          ...common,
          data_json: taskData,
        });
        if (files.length > 0) {
          try {
            const totalBytes = files.reduce((total, file) => total + file.size, 0);
            let completedBytes = 0;
            for (const file of files) {
              await uploadTaskFile(task.id, file, (percentage) => {
                setUploadProgress(
                  ((completedBytes + (file.size * percentage) / 100) / totalBytes) *
                    100,
                );
              });
              completedBytes += file.size;
            }
          } catch (uploadError) {
            await deleteTask(task.id);
            throw uploadError;
          }
        }
      }
      navigate("/tasks");
    } catch (requestError: unknown) {
      if (axios.isAxiosError(requestError)) {
        setError(
          requestError.response?.data?.detail ||
            requestError.message ||
            "Could not create the task.",
        );
      } else {
        setError(
          requestError instanceof Error
            ? requestError.message
            : "Could not create the task.",
        );
      }
    } finally {
      setUploading(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-3xl">
        <CardHeader>
          <CardTitle>Task wizard</CardTitle>
          <CardDescription>
            Create a single task, a multi-question questionnaire, or a task series
            with a separate input file for each task.
          </CardDescription>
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
                  onChange={(event) => {
                    update("task_content_type", event.target.value);
                    setFiles([]);
                    setBulkMode(false);
                  }}
                >
                  <option value="text">Text</option>
                  <option value="image">Image</option>
                  <option value="video">Video</option>
                  <option value="audio">Audio</option>
                </select>
              </div>
              <div>
                <Label className="mb-2">Response type</Label>
                <select
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                  value={form.task_answer_type}
                  onChange={(event) => update("task_answer_type", event.target.value)}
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

            <div>
              <Label className="mb-2">Instructions / question</Label>
              <textarea
                className="min-h-28 w-full rounded-md border bg-background px-3 py-2 text-sm"
                value={form.instruction}
                onChange={(event) => update("instruction", event.target.value)}
                required
              />
            </div>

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
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-medium">Question and response blocks</h2>
                  <Button type="button" variant="outline" onClick={() => setQuestions((items) => [...items, createQuestion()])}>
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
                <Input
                  type="file"
                  accept={`${form.task_content_type}/*`}
                  multiple
                  onChange={(event) => setFiles(Array.from(event.target.files || []))}
                />
                <p className="text-xs text-muted-foreground">Selected: {files.length}</p>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={bulkMode}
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
              <Button type="button" variant="outline" onClick={() => navigate("/tasks")}>
                Cancel
              </Button>
              <Button type="submit" disabled={uploading}>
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
