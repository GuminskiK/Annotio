import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  deleteTask,
  deactivateTask,
  createTaskZipExport,
  exportTaskResults,
  getTask,
  getTaskStats,
  updateTask,
  type Task,
  type TaskAnswerType,
  type TaskContentType,
  type TaskStats,
} from "@/api/tasks";
import { getCampaign, type Campaign } from "@/api/campaigns";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { downloadJson } from "@/lib/downloadJson";
import { useAuth } from "@/context/AuthContext";
import { toast } from "sonner";
import { TaskDetailsEditForm } from "./TaskDetailsEditForm";
import { TaskDetailsSummary } from "./TaskDetailsSummary";

export default function TaskDetailsPage() {
  const { taskId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [task, setTask] = useState<Task | null>(null);
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [stats, setStats] = useState<TaskStats | null>(null);
  const [editForm, setEditForm] = useState({
    reward: "",
    time_limit_minutes: "",
    required_assignments: "",
    max_assignments_per_worker: "",
    unlimited_worker_assignments: false,
    task_content_type: "text" as TaskContentType,
    task_answer_type: "text" as TaskAnswerType,
    data_json: "",
  });
  const [editPending, setEditPending] = useState(false);
  const [deletePending, setDeletePending] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [exportNewOnly, setExportNewOnly] = useState(false);
  const [zipExportPending, setZipExportPending] = useState(false);
  const isOwner = task?.owner_id === user?.id;
  const isEditable = campaign?.status === "draft";
  const canCreateCopy =
    campaign?.status === "draft" || campaign?.status === "paused";
  const taskCompleted = stats !== null && stats.accepted_assignments >= stats.required_assignments;

  const handleTaskExport = async () => {
    if (!taskId) return;
    try {
      const results = await exportTaskResults(taskId, exportNewOnly);
      if (results.results.length === 0) {
        toast.info("There are no new accepted responses to download.");
        return;
      }
      downloadJson(`task-${taskId}-results.json`, results);
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not download task results.");
    }
  };

  const handleTaskZipExport = async () => {
    if (!taskId) return;
    setZipExportPending(true);
    try {
      const job = await createTaskZipExport(taskId, exportNewOnly);
      toast.success("ZIP export queued. Track its progress on the exports page.");
      navigate(`/exports?job=${job.id}`);
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not prepare the task ZIP export.");
    } finally {
      setZipExportPending(false);
    }
  };

  const handleTaskUpdate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!task) return;
    let dataJson: Task["data_json"];
    try {
      const parsed: unknown = JSON.parse(editForm.data_json);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("Task data must be a JSON object.");
      }
      dataJson = parsed as Task["data_json"];
    } catch (requestError) {
      toast.error(
        requestError instanceof Error
          ? requestError.message
          : "Task data must be valid JSON.",
      );
      return;
    }

    setEditPending(true);
    try {
      const updated = await updateTask(task.id, {
        data_json: dataJson,
        reward: editForm.reward,
        time_limit_minutes: Number(editForm.time_limit_minutes),
        required_assignments: Number(editForm.required_assignments),
        max_assignments_per_worker: editForm.unlimited_worker_assignments
          ? null
          : Number(editForm.max_assignments_per_worker),
        task_content_type: editForm.task_content_type,
        task_answer_type: editForm.task_answer_type,
      });
      setTask(updated);
      setEditForm((current) => ({ ...current, data_json: JSON.stringify(updated.data_json, null, 2) }));
      toast.success("Task updated.");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not update the task.");
    } finally {
      setEditPending(false);
    }
  };

  const handleTaskDelete = async () => {
    if (!task || !window.confirm("Permanently delete this draft task?")) {
      return;
    }
    setDeletePending(true);
    try {
      await deleteTask(task.id);
      toast.success("The task was deleted.");
      navigate(`/campaigns/${task.campaign_id}`);
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not delete the task.");
      setDeletePending(false);
    }
  };

  const handleTaskDeactivate = async () => {
    if (
      !task ||
      !window.confirm(
        "End this task? It will stop receiving new reservations. Existing assignments can still finish.",
      )
    ) {
      return;
    }
    setDeletePending(true);
    try {
      setTask(await deactivateTask(task.id));
      toast.success("The task is no longer available for new reservations.");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not end the task.");
    } finally {
      setDeletePending(false);
    }
  };

  const handleTaskCopy = () => {
    if (!task || !campaign) return;
    navigate(
      `/tasks/new?campaign_id=${campaign.id}&source_task_id=${task.id}`,
    );
  };

  useEffect(() => {
    if (!taskId) return;
    getTask(taskId)
      .then(async (taskData) => {
        setTask(taskData);
        setEditForm({
          reward: taskData.reward,
          time_limit_minutes: String(taskData.time_limit_minutes),
          required_assignments: String(taskData.required_assignments),
          max_assignments_per_worker: String(taskData.max_assignments_per_worker ?? 1),
          unlimited_worker_assignments: taskData.max_assignments_per_worker === null,
          task_content_type: taskData.task_content_type,
          task_answer_type: taskData.task_answer_type,
          data_json: JSON.stringify(taskData.data_json, null, 2),
        });
        const [campaignData, taskStats] = await Promise.all([
          getCampaign(taskData.campaign_id),
          getTaskStats(taskId).catch(() => null),
        ]);
        setCampaign(campaignData);
        return taskStats;
      })
      .then(setStats)
      .catch(() => setError("Could not load the task."))
      .finally(() => setLoading(false));
  }, [taskId]);

  if (loading) return <main className="p-8 text-center text-muted-foreground">Loading task...</main>;
  if (error || !task) return <main className="p-8 text-center text-destructive">{error || "Task not found."}</main>;

  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 p-6">
      <TaskDetailsSummary task={task} />
      {isOwner && isEditable && (
        <TaskDetailsEditForm {...{ editForm, setEditForm, editPending, handleTaskUpdate }} />
      )}
      {isOwner && (
        <Card>
          <CardContent className="flex flex-wrap gap-2 p-4">
            {canCreateCopy && (
              <Button variant="outline" onClick={handleTaskCopy}>
                Create a copy
              </Button>
            )}
            {isEditable && (
              <Button
                type="button"
                variant="destructive"
                disabled={deletePending}
                onClick={() => void handleTaskDelete()}
              >
                {deletePending ? "Deleting..." : "Delete draft task"}
              </Button>
            )}
            {campaign?.status === "paused" && task.active && (
              <Button
                type="button"
                variant="destructive"
                disabled={deletePending}
                onClick={() => void handleTaskDeactivate()}
              >
                {deletePending ? "Ending..." : "End task"}
              </Button>
            )}
            {campaign?.status === "paused" && !task.active && (
              <span className="self-center text-sm text-muted-foreground">
                This task is ended and cannot receive new reservations.
              </span>
            )}
            {campaign?.status === "active" && (
              <span className="self-center text-sm text-muted-foreground">
                Pause the campaign before ending this task or creating a copy.
              </span>
            )}
          </CardContent>
        </Card>
      )}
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
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={exportNewOnly}
                  onChange={(event) => setExportNewOnly(event.target.checked)}
                />
                Only new
              </label>
              <Button variant="outline" onClick={() => void handleTaskExport()} disabled={!taskCompleted}>
                Download JSON
              </Button>
              <Button onClick={() => void handleTaskZipExport()} disabled={!taskCompleted || zipExportPending}>
                {zipExportPending ? "Preparing..." : "Prepare full ZIP"}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
    </main>
  );
}
