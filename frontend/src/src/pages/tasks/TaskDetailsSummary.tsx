import type { Task } from "@/api/tasks";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function TaskDetailsSummary({ task }: { task: Task }) {
  return (
    <Card>
      <CardHeader><CardTitle className="text-3xl">{String(task.data_json.instruction || "Task details")}</CardTitle></CardHeader>
      <CardContent className="grid gap-4 sm:grid-cols-2">
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Reward: {task.reward}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Time limit: {task.time_limit_minutes} min</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Required submissions: {task.required_assignments}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Per-user limit: {task.max_assignments_per_worker ?? "Unlimited"}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Content type: {task.task_content_type}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Response type: {task.task_answer_type}</span>
        <span className="text-muted-foreground rounded-full bg-muted px-3 py-1 text-sm capitalize">Availability: {task.active ? "Active" : "Ended"}</span>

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
  );
}
