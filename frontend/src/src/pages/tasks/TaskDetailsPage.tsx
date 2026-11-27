import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { getTask, getTaskStats, type Task, type TaskStats } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function TaskDetailsPage() {
  const { taskId } = useParams();
  const navigate = useNavigate();
  const [task, setTask] = useState<Task | null>(null);
  const [stats, setStats] = useState<TaskStats | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!taskId) return;
    getTask(taskId)
      .then((taskData) => {
        setTask(taskData);
        return getTaskStats(taskId).catch(() => null);
      })
      .then(setStats)
      .catch(() => setError("Nie udało się pobrać taska."))
      .finally(() => setLoading(false));
  }, [taskId]);

  if (loading) return <main className="p-8 text-center text-muted-foreground">Ładowanie taska...</main>;
  if (error || !task) return <main className="p-8 text-center text-destructive">{error || "Nie znaleziono taska."}</main>;

  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 p-6">
      <Button variant="ghost" onClick={() => navigate("/my-tasks")}>← Moje taski</Button>
      <Card>
        <CardHeader><CardTitle className="text-2xl">{String(task.data_json.instruction || "Szczegóły taska")}</CardTitle></CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <p><span className="text-muted-foreground">Nagroda:</span> {task.reward}</p>
          <p><span className="text-muted-foreground">Czas:</span> {task.time_limit_minutes} min</p>
          <p><span className="text-muted-foreground">Wymagane wykonania:</span> {task.required_assignments}</p>
          <p><span className="text-muted-foreground">Typ treści:</span> {task.task_content_type}</p>
          <p><span className="text-muted-foreground">Typ odpowiedzi:</span> {task.task_answer_type}</p>
          <p><span className="text-muted-foreground">Kampania:</span>{" "}
            <button className="text-primary underline" onClick={() => navigate(`/campaigns/${task.campaign_id}`)}>
              {task.campaign_id}
            </button>
          </p>
          {Array.isArray(task.data_json.options) && (
            <div className="sm:col-span-2">
              <p className="mb-1 text-muted-foreground">Opcje</p>
              <ul className="list-inside list-disc">
                {task.data_json.options.map((option, index) => <li key={index}>{String(option)}</li>)}
              </ul>
            </div>
          )}
        </CardContent>
      </Card>
      {stats && (
        <Card>
          <CardHeader><CardTitle>Postęp realizacji</CardTitle></CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <p>Zaakceptowane: {stats.accepted_assignments} / {stats.required_assignments}</p>
            <p>Oczekujące: {stats.submitted_assignments}</p>
            <p>Zarezerwowane: {stats.reserved_assignments}</p>
            <p>Odrzucone: {stats.rejected_assignments}</p>
            <p>Wygasłe: {stats.expired_assignments}</p>
            <p>Postęp: {stats.progress_percentage.toFixed(1)}%</p>
          </CardContent>
        </Card>
      )}
    </main>
  );
}
