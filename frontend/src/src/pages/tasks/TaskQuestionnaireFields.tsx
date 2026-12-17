import type { Dispatch, SetStateAction } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { createQuestion, questionTypes, type QuestionDraft, type SelectedFile } from "./taskWizardHelpers";

type Props = {
  files: SelectedFile[];
  setFiles: Dispatch<SetStateAction<SelectedFile[]>>;
  questions: QuestionDraft[];
  setQuestions: Dispatch<SetStateAction<QuestionDraft[]>>;
  updateQuestion: (id: string, key: keyof QuestionDraft, value: string) => void;
  uploading: boolean;
};

export function TaskQuestionnaireFields({ files, setFiles, questions, setQuestions, updateQuestion, uploading }: Props) {
  return (
    <section className="space-y-4 rounded-lg border p-4">
      <div className="space-y-2">
        <Label>Reference image or video (optional)</Label>
        <Input
          type="file"
          accept="image/*,video/*"
          disabled={uploading}
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            setFiles(
              file
                ? [{ id: crypto.randomUUID(), file }]
                : [],
            );
            event.currentTarget.value = "";
          }}
        />
        {files.map(({ id, file }) => (
          <div
            key={id}
            className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm"
          >
            <span className="min-w-0 truncate">
              {file.name} · {(file.size / (1024 * 1024)).toFixed(1)} MB
            </span>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={uploading}
              onClick={() => setFiles([])}
            >
              Remove
            </Button>
          </div>
        ))}
      </div>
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
          <select
            className="h-9 w-full rounded-md border bg-background px-3 text-sm"
            value={question.answer_type}
            onChange={(event) => updateQuestion(question.id, "answer_type", event.target.value)}
          >
            {questionTypes.map((type) => <option key={type} value={type}>{type}</option>)}
          </select>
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
