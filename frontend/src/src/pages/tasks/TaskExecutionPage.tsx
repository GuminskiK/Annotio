import axios from "axios";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import TaskAssignmentSurface from "@/components/TaskAssignmentSurface";
import {
  deleteAssignmentResponseFile,
  getAssignmentView,
  reserveTask,
  saveAssignmentDraft,
  submitTask,
  uploadAssignmentResponseFile,
  type AssignmentView,
  type ResponseFile,
} from "@/api/tasks";

export default function TaskExecutionPage() {
  const { taskId } = useParams();
  const navigate = useNavigate();
  const [view, setView] = useState<AssignmentView | null>(null);
  const [error, setError] = useState("");
  const [unavailable, setUnavailable] = useState(false);
  const [reservationExpired, setReservationExpired] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!taskId) return;
    setView(null);
    setError("");
    setUnavailable(false);
    setReservationExpired(false);
    reserveTask(taskId)
      .then((assignment) => getAssignmentView(assignment.id))
      .then(setView)
      .catch((requestError: unknown) => {
        if (
          axios.isAxiosError(requestError) &&
          [400, 404, 409].includes(requestError.response?.status ?? 0)
        ) {
          setUnavailable(true);
          return;
        }
        const detail = axios.isAxiosError(requestError)
          ? requestError.response?.data?.detail
          : undefined;
        setError(
          typeof detail === "string"
            ? detail
            : "Could not reserve the task. Please try again.",
        );
      });
  }, [taskId]);

  useEffect(() => {
    if (!view) return;

    const expiresAt = Date.parse(view.expires_at);
    const updateClock = () => {
      const currentTime = Date.now();
      setNow(currentTime);
      if (expiresAt <= currentTime) setReservationExpired(true);
    };

    setReservationExpired(false);
    updateClock();
    const intervalId = window.setInterval(updateClock, 1_000);
    return () => window.clearInterval(intervalId);
  }, [view?.assignment_id, view?.expires_at]);

  if (error) return <main className="p-8 text-center text-destructive">{error}</main>;
  if (unavailable || (view !== null && reservationExpired)) {
    return (
      <main className="mx-auto flex min-h-screen max-w-xl items-center justify-center p-6">
        <section
          className="w-full space-y-4 rounded-lg border p-6 text-center"
          role="status"
        >
          <h1 className="text-xl font-semibold">This task is no longer available</h1>
          <p className="text-muted-foreground">
            {reservationExpired
              ? "Your reservation time has ended, so this task can no longer be submitted. Please choose another available task."
              : "Someone may have taken the last spot, or this task is no longer accepting reservations. Please choose another available task."}
          </p>
          <Button onClick={() => navigate("/tasks")}>
            Back to available tasks
          </Button>
        </section>
      </main>
    );
  }
  if (!view) return <main className="p-8 text-center text-muted-foreground">Loading task...</main>;

  const expiresAt = Date.parse(view.expires_at);
  const remainingMinutes = Math.max(0, Math.ceil((expiresAt - now) / 60_000));

  return (
    <main>
      <div
        className="border-b bg-muted/40 px-6 py-3 text-center text-sm"
        role="timer"
        aria-label={`${remainingMinutes} minutes remaining to submit this task`}
      >
        Time remaining: {remainingMinutes} min
        <span className="ml-2 text-muted-foreground">
          (deadline {new Date(expiresAt).toLocaleTimeString()})
        </span>
      </div>
      <TaskAssignmentSurface
        view={view}
        review={false}
        onSaveDraft={async (draft) => {
          const result = await saveAssignmentDraft(view.assignment_id, draft);
          return result.draft_updated_at;
        }}
        onUploadFiles={async (questionKey, files, onProgress) => {
          const totalBytes = files.reduce((total, file) => total + file.size, 0);
          let completedBytes = 0;
          const uploaded: ResponseFile[] = [];
          for (const file of files) {
            uploaded.push(
              await uploadAssignmentResponseFile(
                view.assignment_id,
                questionKey,
                file,
                (percentage) => {
                  onProgress(
                    totalBytes === 0
                      ? 100
                      : ((completedBytes + (file.size * percentage) / 100) /
                          totalBytes) *
                          100,
                  );
                },
              ),
            );
            completedBytes += file.size;
          }
          return uploaded;
        }}
        onDeleteResponseFile={(fileId) =>
          deleteAssignmentResponseFile(view.assignment_id, fileId)
        }
        onSubmit={async (answer) => {
          if (Date.parse(view.expires_at) <= Date.now()) {
            setReservationExpired(true);
            return;
          }
          await submitTask(view.assignment_id, answer);
          navigate("/tasks");
        }}
      />
    </main>
  );
}
