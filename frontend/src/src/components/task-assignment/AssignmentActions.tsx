import { Button } from "@/components/ui/button";

type Props = {
  review: boolean;
  submitError: string;
  fileError: string;
  uploadProgress: number | null;
  draftSaving: boolean;
  draftError: string;
  draftSavedAt: string | null;
  canSaveDraft: boolean;
  uploadingFiles: boolean;
  hasUnsavedChanges: boolean;
  saveDraft: () => void;
  onReview?: (action: "accept" | "reject") => Promise<void>;
  submit: () => void;
  canSubmit: boolean;
  submitting: boolean;
};

export function AssignmentActions({
  review, submitError, fileError, uploadProgress, draftSaving, draftError,
  draftSavedAt, canSaveDraft, uploadingFiles, hasUnsavedChanges, saveDraft,
  onReview, submit, canSubmit, submitting,
}: Props) {
  return (
    <>
      {!review && submitError && (
        <p className="text-sm text-destructive">{submitError}</p>
      )}
      {!review && fileError && (
        <p className="text-sm text-destructive">{fileError}</p>
      )}
      {!review && uploadProgress !== null && (
        <div className="space-y-1">
          <progress
            className="w-full"
            max={100}
            value={uploadProgress}
            aria-label="Response upload progress"
          />
          <p className="text-xs text-muted-foreground">
            Uploading response files: {Math.round(uploadProgress)}%
          </p>
        </div>
      )}
      {review ? (
        <div className="flex justify-end gap-3">
          <Button variant="destructive" onClick={() => onReview?.("reject")}>Reject</Button>
          <Button onClick={() => onReview?.("accept")}>Approve</Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
          <div aria-live="polite" className="text-sm text-muted-foreground">
            {draftSaving
              ? "Saving progress..."
              : draftError
                ? draftError
                : draftSavedAt
                  ? `Saved at ${new Date(draftSavedAt).toLocaleTimeString()}`
                  : "Progress not saved yet"}
          </div>
          <div className="ml-auto flex items-center gap-3">
            <Button
              type="button"
              variant="outline"
              disabled={
                !canSaveDraft ||
                draftSaving ||
                uploadingFiles ||
                !hasUnsavedChanges
              }
              onClick={saveDraft}
            >
              Save now
            </Button>
            <Button
              onClick={submit}
              disabled={!canSubmit || submitting || uploadingFiles}
            >
              {submitting ? "Submitting..." : "Submit response"}
            </Button>
          </div>
        </div>
      )}
    </>
  );
}
