import type { AssignmentView, ResponseFile } from "@/api/tasks";

export function getInitialAnswers(
  result: AssignmentView["result_data_json"],
  draft: AssignmentView["draft_data_json"],
  files: AssignmentView["result_files"],
  answerType: AssignmentView["task_answer_type"],
  review: boolean,
) {
  const savedResult = review
    ? result
    : draft || result;
  if (answerType === "questionnaire") {
    return { ...(savedResult?.answers || {}) };
  }
  if (answerType === "file") {
    const uploadedIds = files
      .filter((file) => file.question_key === "answer")
      .map((file) => file.id);
    const savedIds = savedResult?.answer;
    return {
      answer:
        Array.isArray(savedIds) && savedIds.length > 0
          ? savedIds
          : uploadedIds,
    };
  }
  return {
    answer:
      savedResult?.answer ||
      (answerType === "multiple_choice" ? [] : ""),
  };
}

export function isAnswerComplete(
  answers: Record<string, string | string[]>,
  uploadedFiles: ResponseFile[],
  key: string,
  type: string,
  answerOptions: string[],
): boolean {
  if (type === "file") {
    const uploadedIds = new Set(
      uploadedFiles
        .filter((file) => file.question_key === key)
        .map((file) => file.id),
    );
    return (
      Array.isArray(answers[key]) &&
      (answers[key] as string[]).some((fileId) => uploadedIds.has(fileId))
    );
  }
  if (type === "text") return typeof answers[key] === "string" && answers[key].trim().length > 0;
  if (type === "single_choice") return answerOptions.includes(String(answers[key] || ""));
  return Array.isArray(answers[key]) && (answers[key] as string[]).some((item) => answerOptions.includes(item));
}
