import { useEffect, useState } from "react";
import type React from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { getMyCampaigns, type Campaign } from "@/api/campaigns";
import {
  createBulkTasks,
  createTask,
  deleteTask,
  uploadTaskFiles,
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
      .catch(() => setError("Nie udało się pobrać kampanii."));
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
    try {
      if (bulkMode && form.task_answer_type === "questionnaire") {
        setError("Zestaw plików nie obsługuje jeszcze odpowiedzi ankietowych.");
        return;
      }
      if (bulkMode && files.length === 0) {
        setError("Wybierz przynajmniej jeden plik do utworzenia serii zadań.");
        return;
      }

      const taskType = form.task_answer_type as TaskAnswerType;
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

      if (bulkMode) {
        await createBulkTasks(
          {
            ...common,
            instruction: form.instruction,
            options: parseOptions(form.options),
            unlimited_worker_assignments: unlimitedWorkerAssignments,
          },
          files,
        );
      } else {
        if (taskType === "questionnaire" && questions.some((question) => !question.prompt.trim())) {
          setError("Uzupełnij treść każdego pytania w ankiecie.");
          return;
        }
        const task = await createTask({
          ...common,
          data_json: {
            instruction: form.instruction,
            options: parseOptions(form.options),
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
          },
        });
        if (files.length > 0) {
          try {
            await uploadTaskFiles(task.id, files);
          } catch (uploadError) {
            await deleteTask(task.id);
            throw uploadError;
          }
        }
      }
      navigate("/tasks");
    } catch (requestError: any) {
      setError(
        requestError.response?.data?.detail || "Nie udało się utworzyć zadania.",
      );
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-3xl">
        <CardHeader>
          <CardTitle>Kreator zadania</CardTitle>
          <CardDescription>
            Twórz pojedyncze zadanie, ankietę z wieloma pytaniami albo serię zadań
            z osobnym plikiem wejściowym dla każdego.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-5" onSubmit={submit}>
            <div>
              <Label className="mb-2">Kampania</Label>
              <select
                className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                value={form.campaign_id}
                onChange={(event) => update("campaign_id", event.target.value)}
                required
              >
                <option value="">Wybierz kampanię</option>
                {campaigns.map((campaign) => (
                  <option key={campaign.id} value={campaign.id}>
                    {campaign.title}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label className="mb-2">Typ treści wejściowej</Label>
                <select
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                  value={form.task_content_type}
                  onChange={(event) => {
                    update("task_content_type", event.target.value);
                    setFiles([]);
                    setBulkMode(false);
                  }}
                >
                  <option value="text">Tekst</option>
                  <option value="image">Obraz</option>
                  <option value="video">Wideo</option>
                  <option value="audio">Dźwięk</option>
                </select>
              </div>
              <div>
                <Label className="mb-2">Typ odpowiedzi</Label>
                <select
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                  value={form.task_answer_type}
                  onChange={(event) => update("task_answer_type", event.target.value)}
                >
                  {answerTypes.map((type) => (
                    <option key={type} value={type}>
                      {type}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label className="mb-2">Wynagrodzenie za wykonanie</Label>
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
                <Label className="mb-2">Czas na wykonanie (min)</Label>
                <Input
                  type="number"
                  min="1"
                  value={form.time_limit_minutes}
                  onChange={(event) => update("time_limit_minutes", event.target.value)}
                  required
                />
              </div>
              <div>
                <Label className="mb-2">Liczba wymaganych wykonań</Label>
                <Input
                  type="number"
                  min="1"
                  value={form.required_assignments}
                  onChange={(event) => update("required_assignments", event.target.value)}
                  required
                />
              </div>
              <div>
                <Label className="mb-2">Limit wykonań na jedną osobę</Label>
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
                  Bez limitu
                </label>
              </div>
            </div>

            <div>
              <Label className="mb-2">Instrukcja / pytanie</Label>
              <textarea
                className="min-h-28 w-full rounded-md border bg-background px-3 py-2 text-sm"
                value={form.instruction}
                onChange={(event) => update("instruction", event.target.value)}
                required
              />
            </div>

            {isChoiceAnswer && (
              <div>
                <Label className="mb-2">Opcje odpowiedzi, jedna w wierszu</Label>
                <textarea
                  className="min-h-24 w-full rounded-md border bg-background px-3 py-2 text-sm"
                  value={form.options}
                  onChange={(event) => update("options", event.target.value)}
                  required
                />
              </div>
            )}

            {form.task_answer_type === "questionnaire" && (
              <section className="space-y-4 rounded-lg border p-4">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-medium">Bloki pytanie – odpowiedź</h2>
                  <Button type="button" variant="outline" onClick={() => setQuestions((items) => [...items, createQuestion()])}>
                    Dodaj pytanie
                  </Button>
                </div>
                {questions.map((question, index) => (
                  <div key={question.id} className="space-y-3 rounded-md bg-muted/40 p-3">
                    <div className="flex items-center justify-between">
                      <Label>Pytanie {index + 1}</Label>
                      {questions.length > 1 && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => setQuestions((items) => items.filter((item) => item.id !== question.id))}
                        >
                          Usuń
                        </Button>
                      )}
                    </div>
                    <Input
                      value={question.prompt}
                      placeholder="Treść pytania"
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
                        placeholder="Opcje odpowiedzi, jedna w wierszu"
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
                <Label>Pliki wejściowe</Label>
                <Input
                  type="file"
                  accept={`${form.task_content_type}/*`}
                  multiple
                  onChange={(event) => setFiles(Array.from(event.target.files || []))}
                />
                <p className="text-xs text-muted-foreground">Wybrano: {files.length}</p>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={bulkMode}
                    onChange={(event) => setBulkMode(event.target.checked)}
                  />
                  Utwórz osobne zadanie dla każdego pliku
                </label>
              </section>
            )}

            {form.task_answer_type === "file" && (
              <p className="text-sm text-muted-foreground">
                Wykonujący będzie mógł dodać do 10 plików odpowiedzi, każdy do 50 MB
                (obrazy, audio, wideo lub PDF).
              </p>
            )}
            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => navigate("/tasks")}>
                Anuluj
              </Button>
              <Button type="submit">{bulkMode ? "Utwórz serię zadań" : "Utwórz zadanie"}</Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
