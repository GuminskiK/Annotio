import type { Dispatch, SetStateAction } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { TaskFilePicker } from "./TaskFilePicker";
import { TaskWizardSelect } from "./TaskWizardSelect";
import { createQuestion, questionTypes, type QuestionDraft } from "./taskWizardHelpers";

type Props = {
  questions: QuestionDraft[];
  setQuestions: Dispatch<SetStateAction<QuestionDraft[]>>;
  updateQuestion: (id: string, key: "prompt" | "answer_type" | "options", value: string) => void;
  uploading: boolean;
};

export function TaskQuestionnaireFields({ questions, setQuestions, updateQuestion, uploading }: Props) {
  return (
    <section className="space-y-4 rounded-lg border p-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-medium">Question and response blocks</h2>
        <Button type="button" variant="outline" disabled={uploading} onClick={() => setQuestions((items) => [...items, createQuestion()])}>
          Add question
        </Button>
      </div>
      {questions.map((question, index) => (
        <div key={question.id} className="space-y-3 rounded-md bg-muted/40 p-3">
          <div className="flex items-center justify-between">
            <Label>Question {index + 1}</Label>
            {questions.length > 1 && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={uploading}
                onClick={() => setQuestions((items) => items.filter((item) => item.id !== question.id))}
              >
                Remove
              </Button>
            )}
          </div>
          <Input
            value={question.prompt}
            placeholder="Question text"
            onChange={(event) => updateQuestion(question.id, "prompt", event.target.value)}
            required
          />
          <div className="space-y-2">
            <Label>Reference image or video (optional)</Label>
            <TaskFilePicker
              accept="image/*,video/*"
              ariaLabel={`Choose reference file for question ${index + 1}`}
              disabled={uploading}
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                if (file) {
                  const referenceFile = { id: crypto.randomUUID(), file };
                  setQuestions((items) => items.map((item) =>
                    item.id === question.id
                      ? { ...item, referenceFile, sourceResource: null }
                      : item,
                  ));
                }
                event.currentTarget.value = "";
              }}
            />
            {(question.referenceFile || question.sourceResource) && (
              <div className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm">
                <span className="min-w-0 truncate">
                  {question.referenceFile?.file.name ?? question.sourceResource?.original_name}
                  {question.referenceFile && (
                    <> · {(question.referenceFile.file.size / (1024 * 1024)).toFixed(1)} MB</>
                  )}
                  {typeof question.sourceResource?.size_bytes === "number" && (
                    <> · {(question.sourceResource.size_bytes / (1024 * 1024)).toFixed(1)} MB</>
                  )}
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  aria-label={`Remove reference file for question ${index + 1}`}
                  disabled={uploading}
                  onClick={() => setQuestions((items) => items.map((item) =>
                    item.id === question.id
                      ? { ...item, referenceFile: null, sourceResource: null }
                      : item,
                  ))}
                >
                  Remove
                </Button>
              </div>
            )}
          </div>
          <TaskWizardSelect
            aria-label={`Question ${index + 1} response type`}
            value={question.answer_type}
            onValueChange={(value) => updateQuestion(question.id, "answer_type", value)}
            options={questionTypes.map((type) => ({ value: type, label: type }))}
          />
          {(question.answer_type === "single_choice" || question.answer_type === "multiple_choice") && (
            <textarea
              className="min-h-20 w-full rounded-md border bg-background px-3 py-2 text-sm"
              value={question.options}
              placeholder="Response options, one per line"
              onChange={(event) => updateQuestion(question.id, "options", event.target.value)}
              required
            />
          )}
        </div>
      ))}
    </section>
  );
}
