import type { Task } from "@/api/tasks"

export function TaskTitleCell({ task }: { task: Task }) {
  return <td className="max-w-sm p-4">
    <p className="line-clamp-2 font-medium">
      {String(task.data_json.instruction || "Untitled task")}
    </p>
  </td>
}

export function TaskTypeCells({ task }: { task: Task }) {
  return <>
    <td className="p-4">{task.task_content_type}</td>
    <td className="p-4">{task.task_answer_type}</td>
  </>
}
