import type { ResponseFile } from "@/api/tasks";
import { Button } from "@/components/ui/button";

type Props = {
  questionKey: string;
  type: string;
  answerOptions: string[];
  answers: Record<string, string | string[]>;
  review: boolean;
  uploadingFiles: boolean;
  uploadedFiles: ResponseFile[];
  updateAnswer: (key: string, value: string | string[]) => void;
  toggleOption: (key: string, option: string) => void;
  uploadFiles: (key: string, files: FileList | null) => Promise<void>;
  removeUploadedFile: (file: ResponseFile) => Promise<void>;
};

export function AssignmentAnswerField({
  questionKey, type, answerOptions, answers, review, uploadingFiles, uploadedFiles,
  updateAnswer, toggleOption, uploadFiles, removeUploadedFile,
}: Props) {
  if (type === "text") {
    return (
      <textarea
        className="min-h-28 w-full rounded-md border bg-background p-3 text-sm"
        value={typeof answers[questionKey] === "string" ? answers[questionKey] as string : ""}
        onChange={(event) => updateAnswer(questionKey, event.target.value)}
        disabled={review}
        placeholder="Enter your answer"
      />
    );
  }
  if (type === "single_choice") {
    return (
      <div className="space-y-2">
        {answerOptions.map((option) => (
          <label key={option} className="flex items-center gap-3 rounded-md border p-3">
            <input
              type="radio"
              name={`answer-${questionKey}`}
              value={option}
              checked={answers[questionKey] === option}
              onChange={() => updateAnswer(questionKey, option)}
              disabled={review}
            />
            {option}
          </label>
        ))}
      </div>
    );
  }
  if (type === "multiple_choice") {
    return (
      <div className="space-y-2">
        {answerOptions.map((option) => (
          <label key={option} className="flex items-center gap-3 rounded-md border p-3">
            <input
              type="checkbox"
              value={option}
              checked={Array.isArray(answers[questionKey]) && (answers[questionKey] as string[]).includes(option)}
              onChange={() => toggleOption(questionKey, option)}
              disabled={review}
            />
            {option}
          </label>
        ))}
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <input
        type="file"
        accept="image/*,audio/*,video/*,application/pdf"
        multiple
        disabled={review || uploadingFiles}
        onChange={(event) => {
          void uploadFiles(questionKey, event.target.files);
          event.currentTarget.value = "";
        }}
      />
      <p className="text-xs text-muted-foreground">Up to 10 files per question and 5 GB total per response.</p>
      {uploadedFiles
        .filter((file) => file.question_key === questionKey)
        .map((file) => (
          <div
            key={file.id}
            className="flex items-center justify-between gap-3 rounded-md border px-3 py-2"
          >
            <span className="truncate text-sm">{file.original_name}</span>
            {!review && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={uploadingFiles}
                onClick={() => void removeUploadedFile(file)}
              >
                Remove
              </Button>
            )}
          </div>
        ))}
    </div>
  );
}
