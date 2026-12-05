import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { exportTaskResults, getTask, getTaskStats, type Task, type TaskStats } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { downloadJson } from "@/lib/downloadJson";
import { useAuth } from "@/context/AuthContext";
import { toast } from "sonner";

export default function TaskDetailsPage() {
  const { taskId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [task, setTask] = useState<Task | null>(null);
  const [stats, setStats] = useState<TaskStats | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const isOwner = task?.owner_id === user?.id;
  const taskCompleted = stats !== null && stats.accepted_assignments >= stats.required_assignments;

  const handleTaskExport = async () => {
    if (!taskId) return;
    try {
      const results = await exportTaskResults(taskId);
      downloadJson(`task-${taskId}-results.json`, results);
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not download task results.");
    }
  };

  useEffect(() => {
    if (!taskId) return;
    getTask(taskId)
      .then((taskData) => {
        setTask(taskData);
        return getTaskStats(taskId).catch(() => null);
      })
      .then(setStats)
      .catch(() => setError("Could not load the task."))
      .finally(() => setLoading(false));
  }, [taskId]);

  if (loading) return <main className="p-8 text-center text-muted-foreground">Loading task...</main>;
  if (error || !task) return <main className="p-8 text-center text-destructive">{error || "Task not found."}</main>;

  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 p-6">
      <Card>
        <CardHeader><CardTitle className="text-3xl">{String(task.data_json.instruction || "Task details")}</CardTitle></CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Reward: {task.reward}</span> 
          <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Time limit: {task.time_limit_minutes} min</span> 
          <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Required submissions: {task.required_assignments}</span> 
          <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Per-user limit: {task.max_assignments_per_worker ?? "Unlimited"}</span> 
          <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Content type: {task.task_content_type}</span> 
          <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Response type: {task.task_answer_type}</span>
          
          {Array.isArray(task.data_json.options) && task.data_json.options.length > 0 && (
            <div className="sm:col-span-2">
              <ul className="list-inside list-disc">
                {task.data_json.options.map((option, index) => <li key={index}>{String(option)}</li>)}
              </ul>
            </div>
          )}
          {task.task_answer_type === "annotation" &&
            Array.isArray(task.data_json.annotation_labels) && (
              <div className="sm:col-span-2">
                <p className="mb-1 text-muted-foreground">Annotation labels</p>
                <ul className="list-inside list-disc">
                  {task.data_json.annotation_labels.map((label, index) => (
                    <li key={index}>{String(label)}</li>
                  ))}
                </ul>
              </div>
            )}
          {task.task_answer_type === "questionnaire" && (
            <div className="sm:col-span-2">
              <p className="mb-1 text-muted-foreground">Questionnaire questions</p>
              <ol className="list-inside list-decimal">
                {(task.data_json.questions || []).map((question) => (
                  <li key={question.id}>{question.prompt} ({question.answer_type})</li>
                ))}
              </ol>
            </div>
          )}
        </CardContent>
      </Card>
      <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Campaign:</span>{" "}
        <button className="text-primary underline" onClick={() => navigate(`/campaigns/${task.campaign_id}`)}>
          {task.campaign_id}
        </button>

      {stats && (
        <Card>
          <CardHeader><CardTitle className="text-2xl">Completion progress</CardTitle></CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Accepted: {stats.accepted_assignments} / {stats.required_assignments}</span>
            <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Pending review: {stats.submitted_assignments}</span>
            <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Reserved: {stats.reserved_assignments}</span>
            <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Rejected: {stats.rejected_assignments}</span>
            <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Expired: {stats.expired_assignments}</span>
            <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Progress: {stats.progress_percentage.toFixed(1)}%</span>
          </CardContent>
        </Card>
      )}
      {isOwner && (
        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-3 p-4">
            <div>
              <p className="font-medium">Task results</p>
              <p className="text-sm text-muted-foreground">
                {taskCompleted
                  ? "Results are available — all required submissions have been accepted."
                  : "Results will be available after all required submissions have been accepted."}
              </p>
            </div>
            <Button onClick={() => void handleTaskExport()} disabled={!taskCompleted}>
              Download results
            </Button>
          </CardContent>
        </Card>
      )}
    </main>
  );
}
