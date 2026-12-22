import type { Dispatch, FormEvent, SetStateAction } from "react";
import type { TaskAnswerType, TaskContentType } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { answerTypeSupportsContent, answerTypesForContent } from "./taskWizardHelpers";

export type TaskEditForm = {
  reward: string;
  time_limit_minutes: string;
  required_assignments: string;
  max_assignments_per_worker: string;
  unlimited_worker_assignments: boolean;
  task_content_type: TaskContentType;
  task_answer_type: TaskAnswerType;
  data_json: string;
};

type Props = {
  editForm: TaskEditForm;
  setEditForm: Dispatch<SetStateAction<TaskEditForm>>;
  editPending: boolean;
  handleTaskUpdate: (event: FormEvent<HTMLFormElement>) => void;
};

export function TaskDetailsEditForm({ editForm, setEditForm, editPending, handleTaskUpdate }: Props) {
  return (
    <Card>
      <CardHeader><CardTitle className="text-xl">Edit task</CardTitle></CardHeader>
      <CardContent>
        <form className="space-y-4" onSubmit={(event) => void handleTaskUpdate(event)}>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="space-y-1 text-sm">
              <span>Reward per submission</span>
              <input
                className="h-9 w-full rounded-md border bg-background px-3"
                type="number"
                min="0"
                step="0.01"
                required
                value={editForm.reward}
                onChange={(event) =>
                  setEditForm((current) => ({ ...current, reward: event.target.value }))
                }
              />
            </label>
            <label className="space-y-1 text-sm">
              <span>Time limit (minutes)</span>
              <input
                className="h-9 w-full rounded-md border bg-background px-3"
                type="number"
                min="1"
                required
                value={editForm.time_limit_minutes}
                onChange={(event) =>
                  setEditForm((current) => ({
                    ...current,
                    time_limit_minutes: event.target.value,
                  }))
                }
              />
            </label>
            <label className="space-y-1 text-sm">
              <span>Required submissions</span>
              <input
                className="h-9 w-full rounded-md border bg-background px-3"
                type="number"
                min="1"
                required
                value={editForm.required_assignments}
                onChange={(event) =>
                  setEditForm((current) => ({
                    ...current,
                    required_assignments: event.target.value,
                  }))
                }
              />
            </label>
            <label className="space-y-1 text-sm">
              <span>Submissions per person</span>
              <input
                className="h-9 w-full rounded-md border bg-background px-3"
                type="number"
                min="1"
                required={!editForm.unlimited_worker_assignments}
                disabled={editForm.unlimited_worker_assignments}
                value={editForm.max_assignments_per_worker}
                onChange={(event) =>
                  setEditForm((current) => ({
                    ...current,
                    max_assignments_per_worker: event.target.value,
                  }))
                }
              />
              <span className="flex items-center gap-2 pt-1">
                <input
                  type="checkbox"
                  checked={editForm.unlimited_worker_assignments}
                  onChange={(event) =>
                    setEditForm((current) => ({
                      ...current,
                      unlimited_worker_assignments: event.target.checked,
                    }))
                  }
                />
                Unlimited
              </span>
            </label>
            <label className="space-y-1 text-sm">
              <span>Content type</span>
              <select
                className="h-9 w-full rounded-md border bg-background px-3"
                value={editForm.task_content_type}
                onChange={(event) =>
                  setEditForm((current) => ({
                    ...current,
                    task_content_type: event.target.value as TaskContentType,
                    task_answer_type: answerTypeSupportsContent(current.task_answer_type, event.target.value)
                      ? current.task_answer_type
                      : "text",
                  }))
                }
              >
                {(["text", "image", "video", "audio", "questionnaire"] as const).map(
                  (contentType) => (
                    <option key={contentType} value={contentType}>
                      {contentType}
                    </option>
                  ),
                )}
              </select>
            </label>
            <label className="space-y-1 text-sm">
              <span>Response type</span>
              <select
                className="h-9 w-full rounded-md border bg-background px-3"
                value={editForm.task_answer_type}
                onChange={(event) =>
                  setEditForm((current) => ({
                    ...current,
                    task_answer_type: event.target.value as TaskAnswerType,
                  }))
                }
              >
                {editForm.task_answer_type === "annotation" && (
                  <option value="annotation">annotation (legacy)</option>
                )}
                {answerTypesForContent(editForm.task_content_type).map((answerType) => (
                  <option key={answerType} value={answerType}>
                    {answerType.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="block space-y-1 text-sm">
            <span>Task data (JSON)</span>
            <textarea
              className="min-h-48 w-full rounded-md border bg-background px-3 py-2 font-mono text-xs"
              required
              value={editForm.data_json}
              onChange={(event) =>
                setEditForm((current) => ({ ...current, data_json: event.target.value }))
              }
            />
          </label>
          <p className="text-xs text-muted-foreground">
            If the new content type does not match uploaded files, the API rejects the update. Update the JSON
            configuration to match the selected response type.
          </p>
          <Button type="submit" disabled={editPending}>
            {editPending ? "Saving..." : "Save task"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
