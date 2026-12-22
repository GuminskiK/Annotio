import type { Task } from "@/api/tasks";
import { isAnnotationAnswer } from "@/api/annotations";
import { Pencil, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

type Props = {
  task: Task;
  onCopy?: () => void;
  onEnd?: () => void;
  onDelete?: () => void;
  statusPending: boolean;
  statusOpen: boolean;
  onStatusOpenChange: (open: boolean) => void;
  statusMessage?: string;
};

export function TaskDetailsSummary({ task, onCopy, onEnd, onDelete, statusPending, statusOpen, onStatusOpenChange, statusMessage }: Props) {
  return (
    <Card>
      <CardHeader>
        <div className="grid grid-cols-[minmax(2rem,1fr)_minmax(0,auto)_minmax(2rem,1fr)] items-center">
          <CardTitle className="col-start-2 min-w-0 break-words text-center text-3xl">{String(task.data_json.instruction || "Task details")}</CardTitle>
          {onCopy && (
            <span className="col-start-3 ml-2 justify-self-start">
              <Button type="button" variant="ghost" size="icon-xs" aria-label="Create a copy" onClick={onCopy}>
                <Plus />
              </Button>
            </span>
          )}
        </div>
      </CardHeader>
      <CardContent className="grid gap-4 sm:grid-cols-3 mt-4">
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Reward: {task.reward}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Time limit: {task.time_limit_minutes} min</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Required submissions: {task.required_assignments}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Per-user limit: {task.max_assignments_per_worker ?? "Unlimited"}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Content type: {task.task_content_type}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Response type: {task.task_answer_type}</span>
        <span className="flex items-center justify-between gap-2 rounded-full bg-muted px-3 py-1 text-sm text-muted-foreground sm:col-start-2">
          <span>Availability: {task.active ? "Active" : "Ended"}</span>
          {(onEnd || onDelete) && (
            <Dialog open={statusOpen} onOpenChange={onStatusOpenChange}>
              <DialogTrigger asChild>
                <Button type="button" variant="ghost" size="icon-xs" aria-label={onEnd ? "End task" : "Delete draft task"}>
                  <Pencil />
                </Button>
              </DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>{onEnd ? "End task?" : "Delete draft task?"}</DialogTitle>
                  <DialogDescription>
                    {onEnd
                      ? "The task will stop receiving new reservations. Existing assignments can still finish."
                      : "This draft task will be permanently deleted."}
                  </DialogDescription>
                </DialogHeader>
                <Button type="button" variant="destructive" disabled={statusPending} onClick={onEnd || onDelete}>
                  {statusPending ? (onEnd ? "Ending..." : "Deleting...") : (onEnd ? "End task" : "Delete draft task")}
                </Button>
              </DialogContent>
            </Dialog>
          )}
        </span>
        {statusMessage && <p className="text-sm text-muted-foreground sm:col-span-3">{statusMessage}</p>}

        {Array.isArray(task.data_json.options) && task.data_json.options.length > 0 && (
          <div className="sm:col-span-2">
            <ul className="list-inside list-disc">
              {task.data_json.options.map((option, index) => <li key={index}>{String(option)}</li>)}
            </ul>
          </div>
        )}
        {isAnnotationAnswer(task.task_answer_type) &&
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
  );
}
