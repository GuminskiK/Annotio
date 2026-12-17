import type { Dispatch, SetStateAction } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { TaskUploadDraft } from "./taskWizardHelpers";

type Props = {
  uploadDraft: TaskUploadDraft;
  resumeFiles: File[];
  setResumeFiles: Dispatch<SetStateAction<File[]>>;
  setResumeError: Dispatch<SetStateAction<string>>;
  setResumeProgress: Dispatch<SetStateAction<number | null>>;
  filesMatch: boolean;
  resumeProgress: number | null;
  resumeError: string;
  resuming: boolean;
  discardUploadDraft: () => void;
  resumeUpload: () => void;
};

export function TaskUploadRecovery({ uploadDraft, resumeFiles, setResumeFiles, setResumeError, setResumeProgress, filesMatch, resumeProgress, resumeError, resuming, discardUploadDraft, resumeUpload }: Props) {
  const recoveryTaskCount = new Set(uploadDraft.entries.map((entry) => entry.taskId)).size;
  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-3xl">
        <CardHeader>
          <CardTitle className="text-lg font-semibold">
            Resume interrupted upload
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-5">
          <p className="text-sm text-muted-foreground">
            {recoveryTaskCount === 1
              ? "The task was already created."
              : `${recoveryTaskCount} tasks were already created.`}{" "}
            Select the same files again to continue uploading; this will not
            create duplicate tasks.
          </p>
          <div className="space-y-2">
            <Label>Files to upload</Label>
            <ul className="list-inside list-disc text-sm">
              {uploadDraft.entries.map((entry, index) => (
                <li key={`${entry.taskId}-${index}`}>
                  {entry.name} · {(entry.size / (1024 * 1024)).toFixed(1)} MB
                </li>
              ))}
            </ul>
            <Input
              type="file"
              accept="image/*,audio/*,video/*"
              multiple
              disabled={resuming}
              onChange={(event) => {
                setResumeFiles(Array.from(event.currentTarget.files || []));
                setResumeError("");
                setResumeProgress(null);
                event.currentTarget.value = "";
              }}
            />
            <p className="text-xs text-muted-foreground">
              If files have identical names, sizes, and modification times,
              select them in their original order.
            </p>
            {resumeFiles.length > 0 && (
              <ul className="list-inside list-disc text-xs text-muted-foreground">
                {resumeFiles.map((file, index) => (
                  <li key={`${file.name}-${index}`}>{file.name}</li>
                ))}
              </ul>
            )}
            {resumeFiles.length > 0 && !filesMatch && (
              <p className="text-sm text-destructive">
                The selected files do not match the saved upload. Choose the same
                files, including their original names.
              </p>
            )}
          </div>
          {resumeProgress !== null && (
            <div className="space-y-1">
              <progress
                className="w-full"
                max={100}
                value={resumeProgress}
                aria-label="Upload recovery progress"
              />
              <p className="text-xs text-muted-foreground">
                Resuming upload: {Math.round(resumeProgress)}%
              </p>
            </div>
          )}
          {resumeError && (
            <p className="text-sm text-destructive">{resumeError}</p>
          )}
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="destructive"
              disabled={resuming}
              onClick={discardUploadDraft}
            >
              Stop incomplete {recoveryTaskCount === 1 ? "task" : "tasks"}
            </Button>
            <Button
              type="button"
              disabled={resuming || !filesMatch}
              onClick={resumeUpload}
            >
              {resuming ? "Resuming..." : "Resume upload"}
            </Button>
          </div>
        </CardContent>
      </Card>
    </main>
  );
}
